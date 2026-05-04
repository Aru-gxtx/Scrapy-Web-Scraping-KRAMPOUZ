from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from copy import copy
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook


ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCE = ROOT / "sources" / "KRAMPOUZ.xlsx"
DEFAULT_OUTPUT = ROOT / "sources" / "KRAMPOUZ_populated.xlsx"
DEFAULT_JSON_DIR = ROOT / "krampouz"

BASE_COLUMNS = 12
GROUP_SHEETS = ("Images", "Overview", "Specs")
NOISE_MARKERS = (
	"search for",
	"we are here",
	"sourceurl",
	"wp.i18n",
	"wp.data",
	"ajaxurl",
	"password strength",
)


def normalize_keys(value: Any) -> list[str]:
	if value is None:
		return []

	text = str(value).strip().upper()
	if not text:
		return []

	keys: list[str] = []
	compact = re.sub(r"[^A-Z0-9]", "", text)
	if compact:
		keys.append(compact)

	for token in re.findall(r"[A-Z0-9]+", text):
		if token and token not in keys:
			keys.append(token)

	digits_only = re.sub(r"\D+", "", text)
	if digits_only and digits_only not in keys:
		keys.append(digits_only)

	return keys


def score_record(record: dict[str, Any]) -> int:
	images = record.get("images") or []
	overview = record.get("overview") or []
	specs = record.get("specs") or []
	return len(images) * 100 + len(overview) * 10 + len(specs)


def load_json_records(json_dir: Path) -> list[dict[str, Any]]:
	records: list[dict[str, Any]] = []
	for path in sorted(json_dir.glob("*.json")):
		with path.open("r", encoding="utf-8") as handle:
			payload = json.load(handle)
		if isinstance(payload, list):
			records.extend([row for row in payload if isinstance(row, dict)])
	return records


def clean_text(value: Any) -> str:
	text = str(value or "")
	text = text.replace("<br>", " ").replace("<br/>", " ").replace("<br />", " ")
	text = re.sub(r"\s+", " ", text).strip()
	return text


def is_noise_line(text: str) -> bool:
	low = text.lower()
	return any(marker in low for marker in NOISE_MARKERS)


def normalize_header(text: str) -> str:
	norm = re.sub(r"[^A-Za-z0-9 ]+", " ", text)
	norm = re.sub(r"\s+", " ", norm).strip()
	return norm.title()


def parse_key_values(values: list[Any]) -> tuple[dict[str, str], list[str]]:
	mapped: dict[str, str] = {}
	notes: list[str] = []

	for raw in values:
		line = clean_text(raw)
		if not line or is_noise_line(line):
			continue

		if ":" in line:
			left, right = line.split(":", 1)
			key = normalize_header(left)
			value = clean_text(right)
			if key and value and 2 <= len(key) <= 50:
				if key in mapped:
					mapped[key] = f"{mapped[key]} | {value}"
				else:
					mapped[key] = value
				continue

		notes.append(line)

	return mapped, notes


def build_group_headers(records: list[dict[str, Any]], group_name: str) -> list[str]:
	if group_name == "Images":
		return ["Primary Image Url", "Additional Image Urls", "Source Page"]

	if group_name == "Overview":
		keys: set[str] = set()
		for record in records:
			values = record.get("overview") or []
			if not isinstance(values, list):
				values = [values]
			kv_map, _ = parse_key_values(values)
			keys.update(kv_map.keys())
		ordered = sorted(keys)
		return ordered + ["Overview Text", "Source Page"]

	keys = set()
	for record in records:
		values = record.get("specs") or []
		if not isinstance(values, list):
			values = [values]
		kv_map, _ = parse_key_values(values)
		keys.update(kv_map.keys())
	ordered = sorted(keys)
	return ordered + ["Additional Specs", "Source Page"]


def build_record_index(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
	indexed: dict[str, list[dict[str, Any]]] = defaultdict(list)
	for record in records:
		for field in (record.get("sku"), record.get("title")):
			for key in normalize_keys(field):
				indexed[key].append(record)
	return indexed


def best_record(index: dict[str, list[dict[str, Any]]], row_values: list[Any]) -> dict[str, Any] | None:
	candidate_keys: list[str] = []
	for value in row_values:
		candidate_keys.extend(normalize_keys(value))

	seen: set[str] = set()
	candidates: list[dict[str, Any]] = []
	for key in candidate_keys:
		if key in seen:
			continue
		seen.add(key)
		candidates.extend(index.get(key, []))

	if not candidates:
		return None

	return max(candidates, key=score_record)


def copy_sheet_layout(source_ws, target_ws) -> None:
	target_ws.sheet_format = copy(source_ws.sheet_format)
	target_ws.sheet_properties = copy(source_ws.sheet_properties)
	target_ws.freeze_panes = source_ws.freeze_panes
	target_ws.sheet_state = source_ws.sheet_state

	target_ws.sheet_view.showGridLines = source_ws.sheet_view.showGridLines
	target_ws.sheet_view.tabSelected = source_ws.sheet_view.tabSelected
	target_ws.sheet_view.topLeftCell = source_ws.sheet_view.topLeftCell

	if source_ws.auto_filter and source_ws.auto_filter.ref:
		target_ws.auto_filter.ref = source_ws.auto_filter.ref

	for merged_range in source_ws.merged_cells.ranges:
		target_ws.merge_cells(str(merged_range))

	for column_letter, dimension in source_ws.column_dimensions.items():
		target_ws.column_dimensions[column_letter].width = dimension.width
		target_ws.column_dimensions[column_letter].hidden = dimension.hidden
		target_ws.column_dimensions[column_letter].bestFit = dimension.bestFit

	for row_index, dimension in source_ws.row_dimensions.items():
		target_ws.row_dimensions[row_index].height = dimension.height
		target_ws.row_dimensions[row_index].hidden = dimension.hidden
		target_ws.row_dimensions[row_index].outlineLevel = dimension.outlineLevel

	for row in source_ws.iter_rows():
		for source_cell in row:
			target_cell = target_ws[source_cell.coordinate]
			target_cell.value = source_cell.value
			if source_cell.has_style:
				target_cell._style = copy(source_cell._style)
			if source_cell.number_format:
				target_cell.number_format = source_cell.number_format
			if source_cell.font:
				target_cell.font = copy(source_cell.font)
			if source_cell.fill:
				target_cell.fill = copy(source_cell.fill)
			if source_cell.border:
				target_cell.border = copy(source_cell.border)
			if source_cell.alignment:
				target_cell.alignment = copy(source_cell.alignment)
			if source_cell.protection:
				target_cell.protection = copy(source_cell.protection)
			if source_cell.hyperlink:
				target_cell._hyperlink = copy(source_cell.hyperlink)
			if source_cell.comment:
				target_cell.comment = copy(source_cell.comment)


def write_group_headers(target_ws, headers: list[str]) -> None:
	header_row = 1
	for offset, header in enumerate(headers):
		cell = target_ws.cell(header_row, BASE_COLUMNS + offset + 1)
		cell.value = header


def write_group_values(target_ws, row_index: int, headers: list[str], values_by_header: dict[str, str]) -> None:
	for offset, header in enumerate(headers, start=1):
		target_ws.cell(row_index, BASE_COLUMNS + offset).value = values_by_header.get(header, "")


def populate_sheet(
	source_ws,
	target_ws,
	index: dict[str, list[dict[str, Any]]],
	records: list[dict[str, Any]],
	group_name: str,
) -> None:
	headers = build_group_headers(records, group_name)
	write_group_headers(target_ws, headers)

	for row_index in range(2, source_ws.max_row + 1):
		row_values = [source_ws.cell(row_index, col).value for col in range(1, min(BASE_COLUMNS, source_ws.max_column) + 1)]
		record = best_record(index, row_values)
		if not record:
			continue

		values_by_header: dict[str, str] = {}

		if group_name == "Images":
			images = record.get("images") or []
			if not isinstance(images, list):
				images = [images]
			images = [clean_text(img) for img in images if clean_text(img)]
			values_by_header["Primary Image Url"] = images[0] if images else ""
			values_by_header["Additional Image Urls"] = "\n".join(images[1:]) if len(images) > 1 else ""
			values_by_header["Source Page"] = clean_text(record.get("source_page"))

		elif group_name == "Overview":
			overview_values = record.get("overview") or []
			if not isinstance(overview_values, list):
				overview_values = [overview_values]
			kv_map, notes = parse_key_values(overview_values)
			for key, value in kv_map.items():
				values_by_header[key] = value
			values_by_header["Overview Text"] = "\n".join(notes)
			values_by_header["Source Page"] = clean_text(record.get("source_page"))

		else:
			spec_values = record.get("specs") or []
			if not isinstance(spec_values, list):
				spec_values = [spec_values]
			kv_map, notes = parse_key_values(spec_values)
			for key, value in kv_map.items():
				values_by_header[key] = value
			values_by_header["Additional Specs"] = "\n".join(notes)
			values_by_header["Source Page"] = clean_text(record.get("source_page"))

		write_group_values(target_ws, row_index, headers, values_by_header)


def create_populated_workbook(source_path: Path, output_path: Path, json_dir: Path) -> Path:
	source_wb = load_workbook(source_path)
	source_ws = source_wb.active

	records = load_json_records(json_dir)
	index = build_record_index(records)

	output_wb = Workbook()
	output_wb.remove(output_wb.active)

	for group_name in GROUP_SHEETS:
		target_ws = output_wb.create_sheet(title=group_name)
		copy_sheet_layout(source_ws, target_ws)
		populate_sheet(source_ws, target_ws, index, records, group_name)

	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_wb.save(output_path)
	return output_path


def parse_args() -> argparse.Namespace:
	parser = argparse.ArgumentParser(description="Populate the KRAMPOUZ workbook from scraped JSON exports.")
	parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE, help="Path to the base KRAMPOUZ.xlsx workbook")
	parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Path for the populated workbook")
	parser.add_argument("--json-dir", type=Path, default=DEFAULT_JSON_DIR, help="Directory containing the scraped JSON files")
	return parser.parse_args()


def main() -> None:
	args = parse_args()
	output = create_populated_workbook(args.source, args.output, args.json_dir)
	print(f"Saved populated workbook to: {output}")


if __name__ == "__main__":
	main()
