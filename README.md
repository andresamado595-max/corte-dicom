# Corte DICOM

Visor en español para comparar imágenes DICOM monocromas, controlar el filtrado y explorar sus cambios de intensidad. La interfaz funciona en escritorio y móvil y abre un atlas cerebral T1 de cinco cortes para practicar.

## Abrir el visor

Requiere Python 3.10 o posterior. Desde la carpeta del proyecto, instala las dependencias e inicia el servidor:

```bash
python -m pip install -r requirements.txt
python server.py
```

Abre [el visor local](http://127.0.0.1:8765/). En **Abrir DICOM** puedes cargar un estudio. Selecciona un corte, ajusta los parámetros y pulsa **Aplicar filtros**. **Análisis 2 × 3** reúne el original normalizado, la reducción de ruido, el resultado, los dos histogramas y los bordes de Canny. Puedes ampliar las imágenes de comparación y descargar el resultado en PNG.

## Usar Google Colab

Abre [el cuaderno en Colab](https://colab.research.google.com/github/andresamado595-max/corte-dicom/blob/main/notebooks/Laboratorio_DICOM.ipynb) y ejecuta las celdas en orden. El cuaderno ofrece las mismas seis vistas con controles interactivos. El ZIP de la versión está disponible en [GitHub](https://github.com/andresamado595-max/corte-dicom/archive/refs/tags/v1.0.0.zip).

## Operaciones y formatos

- La lectura usa `pydicom`. El motor aplica la transformación de modalidad cuando está disponible y normaliza cada fotograma a 8 bits como entrada de OpenCV.
- La secuencia configurable utiliza mediana, medias no locales, CLAHE y nitidez. Los histogramas web comparten una escala logarítmica de frecuencia y representan intensidades antes del pseudocolor. Los bordes de Canny se calculan sobre el resultado en grises.
- Acepta DICOM Part 10 de 8 o 16 bits asignados, monocromos y con uno o varios fotogramas. Admite sintaxis nativas y RLE Lossless. Límite de 64 MiB por archivo y aproximadamente 4 megapíxeles por fotograma.
- El servidor escucha en el propio equipo y conserva los estudios en memoria temporal. El PNG exportado es una imagen derivada de 8 bits. El motor mantiene los bytes del DICOM original intactos.
- Herramienta para docencia e investigación. La visualización utiliza el rango de intensidad de cada fotograma y carece de validación para diagnóstico clínico. En Colab, los datos se procesan en una máquina virtual de Google. Usa archivos de prueba o desidentificados, incluidos los textos grabados en los píxeles.

## Editar y contribuir

Haz un fork, clona tu copia, crea una rama y abre un pull request hacia `main`. La interfaz se edita en `web/` con HTML, CSS y JavaScript. `engine.py` contiene el procesamiento compartido por el visor y el cuaderno. El servidor local está en `server.py`.

Ejecuta las pruebas desde la raíz del proyecto:

```bash
python -m unittest discover -s tests -v
```

El código se distribuye bajo la [licencia MIT](LICENSE). La [muestra de McGill](examples/README.md) y la [fuente Manrope](web/fonts/OFL.txt) conservan sus propias licencias.
