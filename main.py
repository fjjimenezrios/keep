import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple, Set
import re
import html as html_module
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A6, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, Flowable
from reportlab.pdfgen.canvas import Canvas
from PyPDF2 import PdfReader, PdfWriter
from xml.sax.saxutils import escape as xml_escape


def load_note_from_json(file_path: str) -> Dict[str, Any]:
    with open(file_path, "r", encoding="utf-8") as f:
        return json.load(f)


def microseconds_to_local_datetime_str(usec: int) -> str:
    try:
        seconds = usec / 1_000_000
        dt_utc = datetime.fromtimestamp(seconds, tz=timezone.utc)
        dt_local = dt_utc.astimezone()  # convert to local timezone
        return dt_local.strftime("%d/%m/%Y")
    except Exception:
        return ""


def get_labels_string(labels: Any) -> str:
    if isinstance(labels, list):
        collected: List[str] = []
        for item in labels:
            if isinstance(item, dict) and "name" in item and isinstance(item["name"], str):
                collected.append(item["name"].strip())
            elif isinstance(item, str):
                collected.append(item.strip())
        collected = [x for x in collected if x]
        return ", ".join(collected)
    return ""


def normalize_text(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    # Replace Windows newlines, keep paragraphs
    text = text.replace("\r\n", "\n").strip()
    # Strip zero-width characters
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    return text


def sanitize_html_to_plain_text(html_str: str) -> str:
    if not isinstance(html_str, str):
        return ""
    s = html_str
    # Normalize entity casing &NBSP; -> &nbsp;
    s = re.sub(r"&NBSP;", "&nbsp;", s, flags=re.IGNORECASE)
    # Convert common breaks and block ends to newlines
    s = re.sub(r"<\s*br\s*/?\s*>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"</\s*p\s*>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<\s*p\b[^>]*>", "", s, flags=re.IGNORECASE)
    # Remove any remaining tags
    s = re.sub(r"<[^>]+>", "", s)
    # Unescape HTML entities
    s = html_module.unescape(s)
    # Normalize whitespace and zero-width
    s = normalize_text(s)
    # Collapse excessive blank lines to max 2
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def sanitize_unusual_terminators(value: Any) -> Any:
    """Recursively replace Unicode LS/PS (U+2028/U+2029) and similar unusual
    line terminators in strings to standard newlines to avoid editor warnings.
    """
    if isinstance(value, str):
        return value.replace("\u2028", "\n").replace("\u2029", "\n").replace("\r\n", "\n").replace("\r", "\n")
    if isinstance(value, list):
        return [sanitize_unusual_terminators(v) for v in value]
    if isinstance(value, dict):
        return {k: sanitize_unusual_terminators(v) for k, v in value.items()}
    return value


def build_story(title: str, labels: str, content: str, created_at: str, doc_width: float):
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        name="TitleA6",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=16,
        alignment=TA_LEFT,
        spaceAfter=2,
    )

    label_style = ParagraphStyle(
        name="LabelsA6",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        textColor=colors.grey,
        leading=10,
        alignment=TA_LEFT,
        spaceAfter=2,
    )

    date_style = ParagraphStyle(
        name="DateA6",
        parent=label_style,
        alignment=TA_RIGHT,
    )

    content_style = ParagraphStyle(
        name="ContentA6",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=12,
        alignment=TA_LEFT,
    )

    footer_style = ParagraphStyle(
        name="FooterA6",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=8,
        textColor=colors.grey,
        leading=10,
        alignment=TA_CENTER,
    )

    story: List[Any] = []

    # Header row using a custom flowable to ensure the date hits the exact right margin
    class HeaderFlowable(Flowable):
        def __init__(self, labels_text: str, date_text: str):
            super().__init__()
            self.labels_para = Paragraph(labels_text or "", label_style)
            self.date_text = date_text or ""

        def wrap(self, availWidth, availHeight):
            w, h = self.labels_para.wrap(doc_width, availHeight)
            # Height accommodates labels and date (date is a single line ~8pt)
            self._height = max(h, 10)
            return doc_width, self._height

        def draw(self):
            # Draw labels at left
            self.labels_para.drawOn(self.canv, 0, 0)
            # Draw date aligned with the right margin of the text frame
            self.canv.setFont("Helvetica", 8.5)
            self.canv.setFillColor(colors.grey)
            self.canv.drawRightString(doc_width, 0, self.date_text)

    if labels or created_at:
        story.append(HeaderFlowable(labels, created_at))

    if title:
        story.append(Paragraph(title, title_style))

    if content:
        # Escape XML and convert newlines to <br/>
        content_html = xml_escape(content).replace("\n", "<br/>")
        story.append(Paragraph(content_html, content_style))

    story.append(Spacer(1, 6))

    return story


class NumberedCanvas(Canvas):
    """Canvas that draws 'current de total' at bottom-right of each page."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        # Save the current page state but do not emit the page yet
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_page_number(total_pages)
            Canvas.showPage(self)
        Canvas.save(self)

    def _draw_page_number(self, page_count: int):
        # Align footer number with right margin of the text frame
        w, h = landscape(A6)
        x = w - (5 * mm)
        y = 5 * mm
        self.setFont("Helvetica", 8)
        self.setFillColor(colors.grey)
        text = f"{self._pageNumber} de {page_count}"
        self.drawRightString(x, y, text)


def export_note_to_pdf(note: Dict[str, Any], output_pdf_path: str) -> None:
    # Extract fields
    title = note.get("title") or ""
    content = note.get("textContent") or note.get("textContentHtml") or ""
    labels = get_labels_string(note.get("labels"))

    # Prefer plaintext; if html only, sanitize to plain text
    if isinstance(content, str) and "<" in content and ">" in content and not note.get("textContent"):
        content = sanitize_html_to_plain_text(content)

    content = normalize_text(content)

    created_usec = note.get("createdTimestampUsec")
    created_at = microseconds_to_local_datetime_str(created_usec) if isinstance(created_usec, int) else ""

    # Build PDF
    doc = SimpleDocTemplate(
        output_pdf_path,
        pagesize=landscape(A6),
        leftMargin=3 * mm,
        rightMargin=5 * mm,
        topMargin=3 * mm,
        bottomMargin=5 * mm,
        title=title if title else "Nota",
        author="keep-export",
    )

    story = build_story(title=title, labels=labels, content=content, created_at=created_at, doc_width=doc.width)
    doc.build(story, canvasmaker=NumberedCanvas)


def build_single_pdf_for_note(note: Dict[str, Any]) -> bytes:
    buffer = BytesIO()
    # temp doc to measure width for header layout
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A6),
        leftMargin=3 * mm,
        rightMargin=5 * mm,
        topMargin=3 * mm,
        bottomMargin=5 * mm,
        title=note.get("title") or "Nota",
        author="keep-export",
    )

    title = note.get("title") or ""
    content = note.get("textContent") or note.get("textContentHtml") or ""
    labels = get_labels_string(note.get("labels"))

    if isinstance(content, str) and "<" in content and ">" in content and not note.get("textContent"):
        content = sanitize_html_to_plain_text(content)

    content = normalize_text(content)
    created_usec = note.get("createdTimestampUsec")
    created_at = microseconds_to_local_datetime_str(created_usec) if isinstance(created_usec, int) else ""

    story = build_story(
        title=title,
        labels=labels,
        content=content,
        created_at=created_at,
        doc_width=doc.width,
    )
    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes


def main() -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(base_dir, "output_pdfs")
    json_dir = os.path.join(base_dir, "json")
    os.makedirs(output_dir, exist_ok=True)
    if not os.path.isdir(json_dir):
        print("No se encontró la carpeta 'json/'. Crea 'json/' y coloca tus .json dentro.")
        return

    json_files = [f for f in os.listdir(json_dir) if f.lower().endswith(".json")]
    if not json_files:
        print("No se encontraron archivos JSON en la carpeta 'json/'.")
        return

    # Flags
    argv = os.sys.argv[1:]
    combined_mode = any(arg == "--combined" for arg in argv)
    select_mode = any(arg == "--select" for arg in argv)
    with_labels_mode = any(arg == "--with-labels" for arg in argv)

    # Load all notes metadata first (filename -> note, labels)
    notes: List[Tuple[str, Dict[str, Any], Set[str]]] = []
    for filename in json_files:
        file_path = os.path.join(json_dir, filename)
        try:
            note = load_note_from_json(file_path)
        except Exception as e:
            print(f"Error leyendo {filename}: {e}")
            continue
        label_list = note.get("labels")
        label_names: Set[str] = set()
        if isinstance(label_list, list):
            for item in label_list:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    name = item["name"].strip()
                    if name:
                        label_names.add(name)
                elif isinstance(item, str) and item.strip():
                    label_names.add(item.strip())
        if not label_names:
            label_names.add("(sin etiqueta)")
        notes.append((filename, note, label_names))

    # Optional quick filter: only notes that actually have labels
    if with_labels_mode:
        before = len(notes)
        notes = [(f, n, ls) for (f, n, ls) in notes if "(sin etiqueta)" not in ls]
        after = len(notes)
        print(f"Filtradas notas con etiquetas: {after} de {before}")

    # Optional interactive selection by labels
    if select_mode:
        # Aggregate counts per label
        label_to_count: Dict[str, int] = {}
        for _, _, labels in notes:
            for label in labels:
                label_to_count[label] = label_to_count.get(label, 0) + 1

        # Derivatives
        total_notes = len(notes)
        count_with_labels = sum(1 for _, _, ls in notes if "(sin etiqueta)" not in ls)
        ordered_labels = sorted(label_to_count.keys(), key=lambda x: x.lower())

        # Print summary with indexed options
        print("Etiquetas encontradas (nota(s) por etiqueta):")
        print(f"0) Todas: {total_notes}")
        print(f"1) Solo con etiquetas: {count_with_labels}")
        for idx, label in enumerate(ordered_labels, start=2):
            print(f"{idx}) {label}: {label_to_count[label]}")

        # Prompt selection with examples
        raw = input("Escribe etiquetas separadas por coma, 'todos', 'con_etiquetas', o índices ej. 0,1,2: ").strip()
        raw_lower = raw.lower()

        # Helper maps
        lower_map = {k.lower(): k for k in ordered_labels}

        selected_labels: Set[str]
        if raw_lower in ("todos", "0"):
            selected_labels = set(ordered_labels)
        elif raw_lower in ("con_etiquetas", "etiquetas", "1"):
            selected_labels = set(l for l in ordered_labels if l != "(sin etiqueta)")
        else:
            tokens = [t.strip() for t in raw.split(',') if t.strip()]
            selected_labels = set()
            for t in tokens:
                if t.isdigit():
                    idx = int(t)
                    if idx == 0:
                        selected_labels = set(ordered_labels)
                        continue
                    if idx == 1:
                        selected_labels |= set(l for l in ordered_labels if l != "(sin etiqueta)")
                        continue
                    real_idx = idx - 2
                    if 0 <= real_idx < len(ordered_labels):
                        selected_labels.add(ordered_labels[real_idx])
                    else:
                        print(f"Aviso: índice {idx} fuera de rango, ignorado.")
                else:
                    if t.lower() in lower_map:
                        selected_labels.add(lower_map[t.lower()])
                    else:
                        print(f"Aviso: etiqueta '{t}' no encontrada y será ignorada.")

        # Filter notes by selected labels
        filtered: List[Tuple[str, Dict[str, Any], Set[str]]] = []
        for item in notes:
            _, _, labels = item
            if labels & selected_labels:
                filtered.append(item)

        print(f"Notas seleccionadas: {len(filtered)} de {len(notes)}")
        # Optional: list filenames
        for fname, _, _ in filtered[:20]:
            print(f"  - {fname}")
        if len(filtered) > 20:
            print(f"  ... y {len(filtered) - 20} más")

        confirm = input("¿Continuar con estas notas? (s/n): ").strip().lower()
        if confirm not in ("s", "si", "sí", "y", "yes"):
            print("Cancelado por el usuario.")
            return

        notes = filtered
        json_files = [fname for fname, _, _ in notes]

    # Always emit a combined JSON snapshot of the current working set of notes
    try:
        # Sort by first label (alphabetically), unlabeled at the end
        def sort_key_json(item: Tuple[str, Dict[str, Any], Set[str]]):
            _, _, labels = item
            if not labels:
                return "zzz_no_label"
            return min(labels).lower()

        notes_sorted_for_json = sorted(notes, key=sort_key_json)
        raw_combined_json = {
            "generatedAt": datetime.now().astimezone().isoformat(),
            "totalNotes": len(notes_sorted_for_json),
            "notes": [
                {
                    "filename": fname,
                    "labels": sorted(list(ls)),
                    "note": n,
                }
                for (fname, n, ls) in notes_sorted_for_json
            ],
        }
        combined_json = sanitize_unusual_terminators(raw_combined_json)
        combined_json_path = os.path.join(output_dir, "all_notes.json")
        with open(combined_json_path, "w", encoding="utf-8", newline="\n") as jf:
            json.dump(combined_json, jf, ensure_ascii=False, indent=2)
        print(f"Generado JSON combinado: {combined_json_path}")
    except Exception as e:
        print(f"Aviso: no se pudo generar el JSON combinado: {e}")

    if combined_mode:
        # Sort notes by first label alphabetically
        def sort_key(item):
            _, _, labels = item
            if not labels:
                return "zzz_no_label"  # Put unlabeled at end
            return min(labels).lower()
        
        notes_sorted = sorted(notes, key=sort_key)
        
        writer = PdfWriter()
        total_pages_count = 0
        for filename, note, _ in notes_sorted:
            file_path = os.path.join(json_dir, filename)
            try:
                pdf_bytes = build_single_pdf_for_note(note)
            except Exception as e:
                print(f"Error generando PDF en memoria para {filename}: {e}")
                continue

            try:
                reader = PdfReader(BytesIO(pdf_bytes))
            except Exception as e:
                print(f"Error leyendo PDF de {filename}: {e}")
                continue

            # Append pages
            for page in reader.pages:
                writer.add_page(page)
            pages_this_note = len(reader.pages)
            total_pages_count += pages_this_note

            # Pad to even number of pages for duplex
            if len(reader.pages) % 2 == 1:
                # add a blank page with same size
                last_page = reader.pages[-1]
                media_box = last_page.mediabox
                width = float(media_box.width)
                height = float(media_box.height)
                writer.add_blank_page(width=width, height=height)
                total_pages_count += 1

        combined_path = os.path.join(output_dir, "all_notes.pdf")
        try:
            with open(combined_path, "wb") as out_f:
                writer.write(out_f)
            print(f"Generado combinado: {combined_path}")
        except PermissionError:
            # Fallback if file is open/locked: write to timestamped filename
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            alt_path = os.path.join(output_dir, f"all_notes_{ts}.pdf")
            with open(alt_path, "wb") as out_f:
                writer.write(out_f)
            print(
                f"Aviso: '{combined_path}' estaba en uso. Generado combinado como: {alt_path}"
            )
        sheets = (total_pages_count + 1) // 2
        print(f"Páginas totales: {total_pages_count}. Cuartillas (hojas a doble cara): {sheets}")
        print(f"Notas ordenadas por primer label alfabéticamente")
        return

    total_pages_count = 0
    for filename, note, _ in notes:
        file_path = os.path.join(json_dir, filename)

        base_name, _ = os.path.splitext(filename)
        safe_base = "".join(c for c in base_name if c.isalnum() or c in ("-", "_", " ")).strip()
        if not safe_base:
            safe_base = "nota"
        output_pdf_path = os.path.join(output_dir, f"{safe_base}.pdf")

        try:
            pdf_bytes = build_single_pdf_for_note(note)
            reader = PdfReader(BytesIO(pdf_bytes))
            pages_this_note = len(reader.pages)
            total_pages_count += pages_this_note + (1 if pages_this_note % 2 == 1 else 0)
            with open(output_pdf_path, "wb") as f_out:
                f_out.write(pdf_bytes)
            print(f"Generado: {output_pdf_path}")
        except Exception as e:
            print(f"Error exportando {filename} a PDF: {e}")

    sheets = (total_pages_count + 1) // 2
    print(f"Páginas totales (recomendación con padding par): {total_pages_count}. Cuartillas (hojas a doble cara): {sheets}")


if __name__ == "__main__":
    main()

