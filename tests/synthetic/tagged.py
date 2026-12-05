"""Hand-built tagged PDFs (reportlab writes no structure tree).

``table_pdf(rows)`` draws one table whose rows are lists of cells; a cell is
a list of (x, y, size, text) runs in PDF coordinates, all in one marked
content sequence tagged TD. ``tables`` may hold several tables.
"""

from __future__ import annotations


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def tagged_pdf(tables: list[list[list[list[tuple]]]], size=(612, 792)) -> bytes:
    objects: dict[int, bytes] = {}
    content: list[str] = []
    parent_tree: list[int] = []  # MCID -> TD object number
    next_obj = [8]

    def new() -> int:
        next_obj[0] += 1
        return next_obj[0]

    table_refs = []
    for table in tables:
        table_obj = new()
        row_refs = []
        for row in table:
            row_obj = new()
            cell_refs = []
            for cell in row:
                span = ""
                if isinstance(cell, dict):  # {"runs": [...], "colspan": n}
                    span = f" /A << /O /Table /ColSpan {cell['colspan']} >>"
                    cell = cell["runs"]
                cell_obj = new()
                mcid = len(parent_tree)
                parent_tree.append(cell_obj)
                content.append(f"/TD <</MCID {mcid}>> BDC")
                for x, y, size_pt, text in cell:
                    content.append(f"BT /F1 {size_pt} Tf {x} {y} Td ({_escape(text)}) Tj ET")
                content.append("EMC")
                objects[cell_obj] = (
                    f"<< /Type /StructElem /S /TD /P {row_obj} 0 R /Pg 3 0 R /K {mcid}{span} >>"
                ).encode()
                cell_refs.append(cell_obj)
            kids = " ".join(f"{c} 0 R" for c in cell_refs)
            objects[row_obj] = (
                f"<< /Type /StructElem /S /TR /P {table_obj} 0 R /K [{kids}] >>"
            ).encode()
            row_refs.append(row_obj)
        kids = " ".join(f"{r} 0 R" for r in row_refs)
        objects[table_obj] = f"<< /Type /StructElem /S /Table /P 5 0 R /K [{kids}] >>".encode()
        table_refs.append(table_obj)
    stream = "\n".join(content).encode()
    nums = " ".join(f"{c} 0 R" for c in parent_tree)
    kids = " ".join(f"{t} 0 R" for t in table_refs)
    objects[1] = (
        b"<< /Type /Catalog /Pages 2 0 R /StructTreeRoot 5 0 R /MarkInfo << /Marked true >> >>"
    )
    objects[2] = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    objects[3] = (
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] /StructParents 0 "
        "/Resources << /Font << /F1 6 0 R >> >> /Contents 4 0 R >>"
    ).encode()
    objects[4] = (
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
    )
    objects[5] = f"<< /Type /StructTreeRoot /K [{kids}] /ParentTree 7 0 R >>".encode()
    objects[6] = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    objects[7] = f"<< /Nums [0 [{nums}]] >>".encode()
    objects[8] = b"null"
    count = next_obj[0]
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for k in range(1, count + 1):
        offsets[k] = len(out)
        out += f"{k} 0 obj\n".encode() + objects.get(k, b"null") + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {count + 1}\n0000000000 65535 f \n".encode()
    for k in range(1, count + 1):
        out += f"{offsets[k]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {count + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
