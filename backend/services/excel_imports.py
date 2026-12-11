"""Bounded XLSX adapter; academic validation remains in services.imports."""
import csv
import io
import math
from zipfile import BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from xml.etree.ElementTree import ParseError

from core.errors import bad_request
from services.admin_users import MAX_IMPORT_ROWS

MAX_EXPANDED_BYTES = 10 * 1024 * 1024
MAX_MEMBERS = 200
MAX_COLUMNS = 50
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def to_csv(body: bytes, sheet: str | None = None) -> tuple[str, list[int]]:
    """Return canonical CSV plus original nonblank data-row numbers for error reporting.

    No formula evaluation, external-link resolution, macros or database operations.
    Stored import jobs retain canonical CSV for the existing repeat-import operation.
    """
    try:
        with ZipFile(io.BytesIO(body)) as archive:
            members = archive.infolist()
            if len(members) > MAX_MEMBERS or sum(m.file_size for m in members) > MAX_EXPANDED_BYTES:
                raise bad_request("The Excel workbook expands beyond the import limits.")
            if any(m.flag_bits & 1 for m in members):
                raise bad_request("Password-protected Excel workbooks are not supported.")
            if any(m.filename.lower().endswith("vbaproject.bin") for m in members):
                raise bad_request("Macro-enabled workbooks are not supported. Upload a plain .xlsx file.")
        workbook = load_workbook(io.BytesIO(body), read_only=False, data_only=False, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, ValueError, TypeError, IndexError, OSError, ParseError, DefusedXmlException):
        raise bad_request("Upload a valid, unencrypted .xlsx workbook.") from None
    try:
        if sheet is None:
            if len(workbook.worksheets) != 1:
                raise bad_request("This workbook has multiple worksheets. Enter the exact worksheet name to import.")
            worksheet = workbook.worksheets[0]
        else:
            if sheet not in workbook.sheetnames or workbook[sheet] not in workbook.worksheets:
                raise bad_request("The worksheet name was not found. Enter its exact name.")
            worksheet = workbook[sheet]
        if worksheet.max_row > MAX_IMPORT_ROWS + 1 or worksheet.max_column > MAX_COLUMNS:
            raise bad_request(f"Use at most {MAX_IMPORT_ROWS:,} data rows and {MAX_COLUMNS} columns per worksheet.")
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        source_rows = []
        for number, cells in enumerate(worksheet.iter_rows(), start=1):
            values = []
            for cell in cells:
                value = cell.value
                if cell.data_type in ("f", "e"):
                    raise bad_request(f"Cell {cell.coordinate}: replace formulas and Excel errors with verified values.")
                if value is None:
                    values.append("")
                elif isinstance(value, str):
                    values.append(value)
                elif type(value) in (int, float) and math.isfinite(value):
                    values.append(str(int(value)) if value == int(value) else str(value))
                else:
                    raise bad_request(f"Cell {cell.coordinate}: use text or a finite number, not dates or Boolean values.")
            # Formatting on unused columns must not change the expected header.
            while values and not values[-1].strip():
                values.pop()
            if number == 1:
                width = len(values)
            elif any(v.strip() for v in values):
                source_rows.append(number)
            writer.writerow(values + [""] * max(0, width - len(values)))
        return output.getvalue(), source_rows
    finally:
        workbook.close()
