from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from app.connectors.base import ConnectorError, ConnectorSchemaError

XML_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _column_index(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    if letters is None:
        raise ConnectorSchemaError(f"Invalid XLSX cell reference: {reference!r}")
    index = 0
    for character in letters.group(0):
        index = index * 26 + (ord(character) - ord("A") + 1)
    return index


def read_xlsx_rows(path: Path) -> list[list[str]]:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                shared_root = ElementTree.fromstring(
                    archive.read("xl/sharedStrings.xml")
                )
                for item in shared_root.findall(XML_NS + "si"):
                    shared_strings.append(
                        "".join(
                            node.text or ""
                            for node in item.iter(XML_NS + "t")
                        )
                    )
            sheet_names = sorted(
                name
                for name in names
                if name.startswith("xl/worksheets/sheet")
                and name.endswith(".xml")
            )
            if not sheet_names:
                raise ConnectorSchemaError("XLSX has no worksheet")
            sheet_root = ElementTree.fromstring(
                archive.read(sheet_names[0])
            )
    except zipfile.BadZipFile as exc:
        raise ConnectorError(
            f"Export is not a valid XLSX file: {path}"
        ) from exc

    sheet_data = sheet_root.find(XML_NS + "sheetData")
    if sheet_data is None:
        return []
    rows: list[list[str]] = []
    for row_node in sheet_data.findall(XML_NS + "row"):
        values: list[str] = []
        for cell in row_node.findall(XML_NS + "c"):
            reference = cell.get("r")
            if not reference:
                continue
            column = _column_index(reference)
            while len(values) < column:
                values.append("")
            cell_type = cell.get("t")
            raw = cell.find(XML_NS + "v")
            if cell_type == "inlineStr":
                value = "".join(
                    node.text or "" for node in cell.iter(XML_NS + "t")
                )
            elif raw is not None:
                value = raw.text or ""
                if cell_type == "s":
                    try:
                        value = shared_strings[int(value)]
                    except (IndexError, ValueError) as exc:
                        raise ConnectorSchemaError(
                            f"Invalid shared string reference in {reference}"
                        ) from exc
            else:
                value = ""
            values[column - 1] = value
        rows.append(values)
    return rows
