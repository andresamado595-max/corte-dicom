# Atlas cerebral T1 de demostración

`demo.dcm` contiene cinco cortes axiales del atlas poblacional ICBM 152 no lineal simétrico 2009a. El McConnell Brain Imaging Centre de la Universidad McGill creó esta plantilla promediando resonancias magnéticas registradas en un espacio común. Los nombres, identificadores y fechas de pacientes están vacíos. [Descripción del atlas y licencia](https://www.bic.mni.mcgill.ca/ServicesAtlases/ICBM152NLin2009)

## Cómo se obtuvo la muestra

Se utilizó `mni_icbm152_t1_tal_nlin_sym_09a.nii` del [archivo NIfTI original de McGill](https://www.bic.mni.mcgill.ca/~vfonov/icbm/2009/mni_icbm152_nlin_sym_09a_nifti.zip). Su SHA-256 es `6fe69845e234c9e4ca54564f13a5ad214746970a5a1a0eedb4a23d9af59ba8a5`.

1. Se aplicaron la pendiente y el desplazamiento indicados en la cabecera NIfTI y se seleccionaron los planos del atlas situados a 12, 15, 18, 21 y 24 mm sobre el origen del eje Z.
2. Se orientaron los cortes con anterior arriba y lado derecho anatómico a la izquierda. Cada corte conserva sus 197 columnas y 233 filas, con un espaciado de 1 mm por píxel en ambos ejes.
3. Para poder observar el efecto de los filtros se añadió ruido gaussiano de desviación estándar 2,4 sobre los vóxeles de intensidad original superior a 18. El generador PCG64 de NumPy se inicializó con la semilla 152.
4. Las intensidades entre 14 y 93 se proyectaron linealmente en el intervalo de 0 a 4095 y se saturaron los extremos. En la misma máscara se agregaron impulsos negros y blancos con probabilidades del 0,15 % para cada extremo. El archivo contiene cinco fotogramas DICOM de captura secundaria monocroma, codificados a 12 bits sin compresión.

La vista original de la aplicación corresponde al DICOM de demostración con este ruido añadido. Las pruebas con este archivo muestran cómo cambian las intensidades y los bordes al variar los filtros.

## Atribución

El permiso de McGill permite usar, modificar y redistribuir el atlas conservando el aviso de derechos. La licencia original se incluye en [LICENSE-MNI.txt](LICENSE-MNI.txt) y en el propio DICOM.

Fonov y colaboradores describen la generación de las plantillas en sus publicaciones de [2009](https://doi.org/10.1016/S1053-8119(09)70884-5) y [2011](https://doi.org/10.1016/j.neuroimage.2010.07.033).
