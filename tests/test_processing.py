"""Pruebas con datos sintéticos y con el atlas incluido. Ejecutar desde la raíz."""

import base64
import io
import json
import threading
import unittest
from http.client import HTTPConnection

import cv2
import numpy as np
from pydicom import dcmwrite
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, RLELossless, SecondaryCaptureImageStorage, generate_uid

from engine import StudyError, decode_frame, load_study, process
from server import LocalServer


def make_dicom(data, **attributes):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    ds = FileDataset(None, {}, file_meta=meta, preamble=bytes(128))
    ds.SOPClassUID = meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.PatientName = "SYNTHETIC^TEST"
    ds.PatientID = "EXAMPLE"
    ds.Modality = "OT"
    ds.Rows, ds.Columns = data.shape[-2:]
    ds.NumberOfFrames = len(data) if data.ndim == 3 else 1
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsStored = ds.BitsAllocated = data.dtype.itemsize * 8
    ds.HighBit = ds.BitsStored - 1
    ds.PixelRepresentation = int(np.issubdtype(data.dtype, np.signedinteger))
    ds.PixelData = data.tobytes()
    compressed = attributes.pop("rle", False)
    for key, value in attributes.items():
        setattr(ds, key, value)
    if compressed:
        ds.compress(RLELossless)
    stream = io.BytesIO()
    dcmwrite(stream, ds, enforce_file_format=True)
    return stream.getvalue()


IDENTITY = {"median": 1, "nlm": 0, "clahe": 0, "sharpen": False, "colormap": "gray"}


class EngineTests(unittest.TestCase):
    def test_multiframe_and_polarity(self):
        a = np.arange(256, dtype=np.uint8).reshape(16, 16)
        data = make_dicom(np.stack([a, a.T]), PhotometricInterpretation="MONOCHROME1")
        study = load_study(data)
        self.assertEqual(study.metadata["frames"], 2)
        self.assertNotIn("PatientID", study.metadata)
        np.testing.assert_array_equal(decode_frame(study, 1), 255 - a.T)
        with self.assertRaises(StudyError):
            decode_frame(study, 2)

    def test_signed_data_with_padding_and_negative_rescale(self):
        a = np.array([[-32000, -100], [0, 100]], dtype=np.int16)
        study = load_study(make_dicom(a, PixelPaddingValue=-32000, RescaleSlope="-2", RescaleIntercept="7"))
        np.testing.assert_array_equal(decode_frame(study, 0), [[0, 255], [128, 0]])

    def test_histograms_identity_color_and_rle(self):
        a = np.arange(256, dtype=np.uint8).reshape(16, 16)
        study = load_study(make_dicom(a, rle=True))
        for palette in ("gray", "bone", "jet", "ocean"):
            views = process(study, dict(IDENTITY, colormap=palette))
            np.testing.assert_array_equal(views["original"], a)
            np.testing.assert_array_equal(views["denoised"], a)
            self.assertEqual(views["histResult"], [1] * 256)
            self.assertEqual(views["histOriginal"], views["histResult"])
            if palette == "gray":
                np.testing.assert_array_equal(views["result"], a)
            else:
                self.assertEqual(views["result"].shape, (16, 16, 3))

    def test_filter_stages_match_opencv(self):
        a = np.random.default_rng(28).integers(0, 256, (64, 64), dtype=np.uint8)
        a[0, :2] = [0, 255]
        raw = make_dicom(a)
        study = load_study(raw)
        views = process(study, {"median": 5, "nlm": 8, "clahe": 3, "sharpen": True, "colormap": "bone"})
        denoised = cv2.fastNlMeansDenoising(cv2.medianBlur(a, 5), None, 8, 7, 21)
        gray = cv2.createCLAHE(3, (8, 8)).apply(denoised)
        kernel = np.full((3, 3), -1.0)
        kernel[1, 1] = 9
        gray = cv2.filter2D(gray, -1, kernel)
        np.testing.assert_array_equal(views["denoised"], denoised)
        np.testing.assert_array_equal(views["edges"], cv2.Canny(gray, 40, 120))
        np.testing.assert_array_equal(views["result"], cv2.applyColorMap(gray, cv2.COLORMAP_BONE))
        self.assertEqual(views["histResult"], np.bincount(gray.ravel(), minlength=256).tolist())
        self.assertEqual(study.source, raw)

    def test_unsupported_inputs_and_parameters(self):
        a = np.zeros((10, 10), dtype=np.uint16)
        for invalid in (b"x", make_dicom(a, PhotometricInterpretation="RGB", SamplesPerPixel=3)):
            with self.assertRaises(StudyError):
                load_study(invalid)
        study = load_study(make_dicom(a))
        for options in ({"median": 2}, {"nlm": -1}, {"clahe": 9}, {"sharpen": "false"}, {"colormap": "x"}):
            with self.assertRaises(StudyError):
                process(study, options)
        np.testing.assert_array_equal(process(study, IDENTITY)["result"], np.zeros((10, 10)))


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LocalServer(0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def request(self, method, path, data=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request(method, path, body=data)
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_demo_and_six_views(self):
        status, uploaded = self.request("GET", "/api/demo")
        self.assertEqual(status, 200)
        self.assertEqual(uploaded["meta"]["modality"], "MR")
        status, views = self.request("POST", "/api/process", json.dumps({"id": uploaded["id"], "frame": 2}))
        self.assertEqual(status, 200)
        pixels = uploaded["meta"]["width"] * uploaded["meta"]["height"]
        for key in ("histOriginal", "histResult"):
            self.assertEqual(len(views[key]), 256)
            self.assertEqual(sum(views[key]), pixels)
        for key in ("original", "denoised", "result", "edges"):
            prefix, payload = views[key].split(",")
            self.assertEqual(prefix, "data:image/png;base64")
            self.assertTrue(base64.b64decode(payload).startswith(b"\x89PNG"))

    def test_file_upload_and_errors(self):
        data = make_dicom(np.zeros((32, 32), np.uint16))
        status, uploaded = self.request("POST", "/api/study", data)
        self.assertEqual(status, 200)
        self.assertNotIn("EXAMPLE", str(uploaded))
        status, _ = self.request("POST", "/api/process", json.dumps({"id": uploaded["id"]}))
        self.assertEqual(status, 200)
        for endpoint, body, code in (("/api/study", b"invalid", 422), ("/api/process", "[]", 400),
                                     ("/api/process", '{"id":"missing"}', 410)):
            status, error = self.request("POST", endpoint, body)
            self.assertEqual(status, code)
            self.assertIsInstance(error["error"], str)


if __name__ == "__main__":
    unittest.main()
