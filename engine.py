"""Procesamiento reproducible por fotograma. Las imágenes derivadas son de 8 bits."""

import base64
import io
import math
from dataclasses import dataclass

import cv2
import numpy as np
from pydicom import dcmread
from pydicom.filereader import read_dataset, read_preamble
from pydicom.pixels import apply_modality_lut, pixel_array
from pydicom.uid import ExplicitVRBigEndian, ExplicitVRLittleEndian, ImplicitVRLittleEndian, RLELossless

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_FRAME_PIXELS = 2048 * 2048
SUPPORTED_SYNTAXES = {ImplicitVRLittleEndian, ExplicitVRLittleEndian, ExplicitVRBigEndian, RLELossless}
COLORMAPS = {"bone": cv2.COLORMAP_BONE, "jet": cv2.COLORMAP_JET, "ocean": cv2.COLORMAP_OCEAN}
SHARPEN_KERNEL = np.array([[-1, -1, -1], [-1, 9, -1], [-1, -1, -1]], dtype=np.float32)


class StudyError(ValueError):
    """Error apto para mostrar en la interfaz, sin etiquetas identificadoras."""


@dataclass
class Study:
    source: bytes
    header: object
    metadata: dict


def first_item(dataset, name):
    sequence = getattr(dataset, name, None)
    return sequence[0] if sequence else None


def frame_attribute(header, frame, sequence_name):
    per_frame = getattr(header, "PerFrameFunctionalGroupsSequence", [])
    groups = [per_frame[frame] if frame < len(per_frame) else None,
              first_item(header, "SharedFunctionalGroupsSequence")]
    for group in groups:
        item = first_item(group, sequence_name)
        if item is not None:
            return item
    return header


def read_spacing(header):
    measures = frame_attribute(header, 0, "PixelMeasuresSequence")
    try:
        row, column = map(float, measures.PixelSpacing)
        if all(math.isfinite(value) and value > 0 for value in (row, column)):
            return [row, column]
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def load_study(source):
    if not source or len(source) > MAX_FILE_BYTES:
        raise StudyError("Selecciona un archivo DICOM de hasta 64 MiB.")
    try:
        stream = io.BytesIO(source)
        read_preamble(stream, force=False)
        # Comprueba la sintaxis antes de descomprimir el conjunto de datos.
        file_meta = read_dataset(stream, False, True, stop_when=lambda tag, vr, length: tag.group != 2)
        if file_meta.TransferSyntaxUID not in SUPPORTED_SYNTAXES:
            raise StudyError("Sintaxis DICOM no admitida. Exporta una copia sin compresión o RLE Lossless.")
        stream.seek(0)
        header = dcmread(stream, stop_before_pixels=True)
        if int(header.SamplesPerPixel) != 1 or header.PhotometricInterpretation not in ("MONOCHROME1", "MONOCHROME2"):
            raise StudyError("Selecciona una imagen DICOM monocroma (MONOCHROME1 o MONOCHROME2).")
        width, height = int(header.Columns), int(header.Rows)
        frames = int(getattr(header, "NumberOfFrames", 1))
        allocated, stored = int(header.BitsAllocated), int(header.BitsStored)
        if width < 1 or height < 1 or width * height > MAX_FRAME_PIXELS or max(width, height) > 8192:
            raise StudyError("El fotograma supera el límite de 4 megapíxeles o sus dimensiones son inválidas.")
        if not 1 <= frames <= 4096:
            raise StudyError("El número de fotogramas debe estar entre 1 y 4096.")
        if allocated not in (8, 16) or not 1 <= stored <= allocated:
            raise StudyError("Selecciona un DICOM de 8 o 16 bits asignados.")
        metadata = {
            "modality": str(getattr(header, "Modality", "") or "—"),
            "bodyPart": str(getattr(header, "BodyPartExamined", "") or "—"),
            "width": width, "height": height, "bits": stored, "frames": frames,
            "spacing": read_spacing(header),
        }
        study = Study(source, header, metadata)
        # Confirma que exista un primer fotograma decodificable antes de aceptar el archivo.
        decode_frame(study, 0)
        return study
    except StudyError:
        raise
    except Exception:
        raise StudyError("No se pudo leer el DICOM. Comprueba que contiene una imagen y conserva la cabecera del archivo.") from None


def decode_frame(study, index):
    if type(index) is not int or not 0 <= index < study.metadata["frames"]:
        raise StudyError("Selecciona un fotograma válido.")
    try:
        raw = pixel_array(io.BytesIO(study.source), index=index)
        if raw.shape != (study.metadata["height"], study.metadata["width"]):
            raise StudyError("El fotograma no coincide con sus dimensiones declaradas.")
        transform = frame_attribute(study.header, index, "PixelValueTransformationSequence")
        values = np.asarray(apply_modality_lut(raw, transform), dtype=np.float32)
        if not np.isfinite(values).all():
            raise StudyError("La transformación de intensidad contiene valores inválidos.")
        padding = getattr(study.header, "PixelPaddingValue", None)
        valid = None
        if padding is not None:
            endpoint = getattr(study.header, "PixelPaddingRangeLimit", padding)
            low, high = sorted((int(padding), int(endpoint)))
            valid = ((raw < low) | (raw > high)).astype(np.uint8)
        gray = cv2.normalize(values, None, 0, 255, cv2.NORM_MINMAX, cv2.CV_8U, mask=valid)
        if study.header.PhotometricInterpretation == "MONOCHROME1":
            gray = 255 - gray
        if valid is not None:
            gray[valid == 0] = 0
        return gray
    except StudyError:
        raise
    except Exception:
        raise StudyError("No se pudo decodificar este fotograma. Verifica los datos de píxel y la cabecera DICOM.") from None


def bounded_number(options, key, default, maximum):
    value = options.get(key, default)
    if type(value) not in (int, float) or not 0 <= value <= maximum:
        raise StudyError(f"El parámetro {key} debe estar entre 0 y {maximum}.")
    return float(value)


def process(study, options):
    median = options.get("median", 3)
    if type(median) is not int or median not in (1, 3, 5, 7, 9):
        raise StudyError("La ventana de mediana debe ser 1, 3, 5, 7 o 9.")
    nlm = bounded_number(options, "nlm", 5, 30)
    clahe = bounded_number(options, "clahe", 2, 8)
    sharpen = options.get("sharpen", False)
    colormap = options.get("colormap", "gray")
    if type(sharpen) is not bool or colormap not in ("gray", *COLORMAPS):
        raise StudyError("La selección de nitidez o pseudocolor es inválida.")

    original = decode_frame(study, options.get("frame", 0))
    denoised = cv2.medianBlur(original, median) if median > 1 else original
    if nlm:
        denoised = cv2.fastNlMeansDenoising(denoised, None, nlm, 7, 21)
    enhanced = cv2.createCLAHE(clipLimit=clahe, tileGridSize=(8, 8)).apply(denoised) if clahe else denoised
    if sharpen:
        enhanced = cv2.filter2D(enhanced, -1, SHARPEN_KERNEL)
    result = cv2.applyColorMap(enhanced, COLORMAPS[colormap]) if colormap != "gray" else enhanced
    return {
        "original": original, "denoised": denoised, "result": result,
        "edges": cv2.Canny(enhanced, 40, 120),
        "histOriginal": np.bincount(original.ravel(), minlength=256).tolist(),
        "histResult": np.bincount(enhanced.ravel(), minlength=256).tolist(),
    }


def encode_views(views):
    response = dict(views)
    for key in ("original", "denoised", "result", "edges"):
        ok, png = cv2.imencode(".png", views[key])
        if not ok:
            raise StudyError("No se pudo generar la vista PNG.")
        response[key] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return response
