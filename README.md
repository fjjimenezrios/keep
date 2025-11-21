## Exportar notas JSON a PDFs A6 (apaisado)

Genera un PDF A6 apaisado (landscape) por cada archivo `.json` dentro de la carpeta `json/`, con este diseño: etiquetas (labels), título, contenido y fecha de creación. También puede generar un único PDF con todas las notas, asegurando paginación par para impresión a doble cara.

### Requisitos

- Python 3.9+

### Instalación

```bash
pip install -r requirements.txt
```

### Uso

Coloca tus archivos `.json` dentro de `json/` y ejecuta el script desde esta carpeta:

```bash
python main.py
```

Para generar un único PDF con todas las notas (duplex-safe) leyendo desde `json/`:

```bash
python main.py --combined
```

Los PDFs se guardan en la carpeta `output_pdfs`.

### Notas

- Lee `title`, `textContent` (si no hay, intenta `textContentHtml`), `labels[].name` y `createdTimestampUsec`.
- La fecha se convierte a tu zona horaria local y se muestra como `DD/MM/YYYY`.
- El contenido se adapta con saltos de línea simples para ajustarse al tamaño A6.

