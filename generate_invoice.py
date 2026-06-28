#!/usr/bin/env python3
"""Генератор PDF-счетов из CSV/JSON данных и HTML-шаблонов."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"
FONTS_DIR = BASE_DIR / "fonts"

INVOICE_ID_FIELD = "invoice_id"
FONT_CANDIDATES: list[Path] = [
    FONTS_DIR / "DejaVuSans.ttf",
    FONTS_DIR / "Roboto-Regular.ttf",
]

SYSTEM_FONT_CANDIDATES: list[Path] = []
if platform.system() == "Windows":
    _win_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    SYSTEM_FONT_CANDIDATES = [
        _win_fonts / "arial.ttf",
        _win_fonts / "segoeui.ttf",
        _win_fonts / "calibri.ttf",
    ]
elif platform.system() == "Darwin":
    SYSTEM_FONT_CANDIDATES = [
        Path("/Library/Fonts/Arial.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/Library/Fonts/Roboto-Regular.ttf"),
    ]


def configure_console() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


def print_header(title: str) -> None:
    line = "=" * len(title)
    print(f"\n{line}\n{title}\n{line}")


def print_menu(title: str, items: list[str]) -> None:
    print_header(title)
    if not items:
        print("  (нет доступных вариантов)")
        return
    for index, item in enumerate(items, start=1):
        print(f"  {index}. {item}")
    print()


def prompt_choice(prompt: str, count: int) -> int:
    while True:
        raw = input(f"{prompt} [1-{count}]: ").strip()
        if not raw.isdigit():
            print("Введите номер из списка.")
            continue
        choice = int(raw)
        if 1 <= choice <= count:
            return choice - 1
        print(f"Номер должен быть от 1 до {count}.")


def list_data_files() -> list[Path]:
    files: list[Path] = []
    if not DATA_DIR.exists():
        return files
    for path in sorted(DATA_DIR.iterdir()):
        if path.is_file() and path.suffix.lower() in {".csv", ".json"}:
            files.append(path)
    return files


def list_templates() -> list[Path]:
    files: list[Path] = []
    if not TEMPLATES_DIR.exists():
        return files
    for path in sorted(TEMPLATES_DIR.iterdir()):
        if path.is_file() and path.suffix.lower() in {".html", ".htm"}:
            files.append(path)
    return files


def find_font() -> Path | None:
    for font_path in FONT_CANDIDATES + SYSTEM_FONT_CANDIDATES:
        if font_path.exists():
            return font_path
    return None


def build_font_css(font_path: Path) -> str:
    font_url = font_path.resolve().as_uri()
    return (
        "<style>"
        "@font-face {"
        f"font-family: 'InvoiceFont';"
        f"src: url('{font_url}');"
        "}"
        "body, table, th, td, h1, div { font-family: 'InvoiceFont', sans-serif; }"
        "</style>"
    )


def load_invoices_from_json(path: Path) -> dict[str, dict[str, Any]]:
    with path.open(encoding="utf-8") as file:
        payload = json.load(file)

    if isinstance(payload, dict):
        records = payload.get("invoices", payload)
        if isinstance(records, dict):
            return {str(key): normalize_invoice(value, str(key)) for key, value in records.items()}
        if isinstance(records, list):
            payload = records
        else:
            raise ValueError("JSON должен содержать список счетов или словарь с ключом 'invoices'.")

    if not isinstance(payload, list):
        raise ValueError("JSON должен содержать список счетов.")

    invoices: dict[str, dict[str, Any]] = {}
    for record in payload:
        invoice = normalize_invoice(record)
        invoices[str(invoice[INVOICE_ID_FIELD])] = invoice
    return invoices


def load_invoices_from_csv(path: Path) -> dict[str, dict[str, Any]]:
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    frame.columns = [column.strip().lower() for column in frame.columns]

    if INVOICE_ID_FIELD not in frame.columns:
        raise ValueError(f"В CSV отсутствует обязательная колонка '{INVOICE_ID_FIELD}'.")

    invoices: dict[str, dict[str, Any]] = {}
    for invoice_id, group in frame.groupby(INVOICE_ID_FIELD, sort=False):
        first = group.iloc[0]
        items = []
        total = 0.0

        for _, row in group.iterrows():
            quantity = float(row.get("quantity") or row.get("количество") or 1)
            price = float(row.get("price") or row.get("цена") or 0)
            item_name = (
                row.get("item_name")
                or row.get("name")
                or row.get("товар")
                or "Позиция"
            )
            items.append(
                {
                    "name": str(item_name),
                    "quantity": quantity,
                    "price": price,
                }
            )
            total += quantity * price

        invoice = {
            INVOICE_ID_FIELD: str(invoice_id),
            "date": str(first.get("date", "")),
            "customer_name": str(first.get("customer_name", "")),
            "customer_address": str(first.get("customer_address", "")),
            "items": items,
            "total": float(first.get("total") or total),
        }
        invoices[str(invoice_id)] = invoice

    return invoices


def normalize_invoice(record: dict[str, Any], fallback_id: str | None = None) -> dict[str, Any]:
    invoice_id = str(record.get(INVOICE_ID_FIELD, fallback_id or "")).strip()
    if not invoice_id:
        raise ValueError("У каждого счёта должен быть invoice_id.")

    items = []
    raw_items = record.get("items", [])
    total = 0.0

    for item in raw_items:
        quantity = float(item.get("quantity", 1))
        price = float(item.get("price", 0))
        items.append(
            {
                "name": str(item.get("name", "Позиция")),
                "quantity": quantity,
                "price": price,
            }
        )
        total += quantity * price

    return {
        INVOICE_ID_FIELD: invoice_id,
        "date": str(record.get("date", "")),
        "customer_name": str(record.get("customer_name", "")),
        "customer_address": str(record.get("customer_address", "")),
        "items": items,
        "total": float(record.get("total", total)),
    }


def load_invoices(path: Path) -> dict[str, dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return load_invoices_from_json(path)
    if suffix == ".csv":
        return load_invoices_from_csv(path)
    raise ValueError(f"Неподдерживаемый формат файла: {path.name}")


def render_html(template_path: Path, invoice: dict[str, Any], font_css: str) -> str:
    template_text = template_path.read_text(encoding="utf-8")
    env = Environment(autoescape=False)
    rendered = env.from_string(template_text).render(**invoice)

    if "</head>" in rendered:
        return rendered.replace("</head>", f"{font_css}</head>", 1)
    return f"<!DOCTYPE html><html><head><meta charset='UTF-8'>{font_css}</head><body>{rendered}</body></html>"


def generate_pdf(html_content: str, output_path: Path) -> None:
    try:
        from weasyprint import HTML
    except OSError as error:
        hint = (
            "На Windows установите GTK3 Runtime: "
            "https://github.com/nickvidal/weasyprint-windows/releases"
        )
        if platform.system() == "Darwin":
            hint = "На macOS выполните: brew install pango gdk-pixbuf libffi"
        raise RuntimeError(f"WeasyPrint недоступен: {error}\n{hint}") from error

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    HTML(string=html_content, base_url=str(BASE_DIR)).write_pdf(str(output_path))


def open_pdf(path: Path) -> None:
    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(path)  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except OSError as error:
        print(f"Не удалось открыть PDF автоматически: {error}")
        print(f"Файл сохранён: {path}")


def main() -> int:
    configure_console()
    print_header("Генератор PDF-счетов")

    data_files = list_data_files()
    templates = list_templates()

    print_menu("Доступные файлы с данными", [path.name for path in data_files])
    print_menu("Доступные HTML-шаблоны", [path.name for path in templates])

    if not data_files:
        print(f"Добавьте CSV или JSON файлы в каталог: {DATA_DIR}")
        return 1
    if not templates:
        print(f"Добавьте HTML-шаблоны в каталог: {TEMPLATES_DIR}")
        return 1

    data_index = prompt_choice("Выберите файл данных", len(data_files))
    template_index = prompt_choice("Выберите HTML-шаблон", len(templates))

    selected_data = data_files[data_index]
    selected_template = templates[template_index]

    try:
        invoices = load_invoices(selected_data)
    except (ValueError, json.JSONDecodeError, pd.errors.EmptyDataError) as error:
        print(f"Ошибка чтения данных: {error}")
        return 1

    invoice_ids = sorted(invoices.keys())
    print_menu("Доступные счета (invoice_id)", invoice_ids)
    if not invoice_ids:
        print("В выбранном файле нет счетов.")
        return 1

    invoice_index = prompt_choice("Выберите invoice_id", len(invoice_ids))
    invoice_id = invoice_ids[invoice_index]
    invoice = invoices[invoice_id]

    font_path = find_font()
    if font_path is None:
        print(
            f"Предупреждение: шрифт не найден. "
            f"Положите DejaVuSans.ttf или Roboto-Regular.ttf в {FONTS_DIR}. "
            "Кириллица может отображаться некорректно."
        )
        font_css = ""
    else:
        print(f"Шрифт: {font_path.name}")
        font_css = build_font_css(font_path)

    html_content = render_html(selected_template, invoice, font_css)
    output_name = f"invoice_{invoice_id}.pdf".replace("/", "_").replace("\\", "_")
    output_path = OUTPUT_DIR / output_name

    print(f"\nГенерация PDF для счёта {invoice_id}...")
    try:
        generate_pdf(html_content, output_path)
    except Exception as error:
        print(f"Ошибка генерации PDF: {error}")
        if platform.system() == "Windows":
            print(
                "На Windows для WeasyPrint может потребоваться установка GTK3 "
                "(см. https://doc.courtbouillon.org/weasyprint/stable/first_steps.html)."
            )
        return 1

    print(f"PDF сохранён: {output_path}")
    open_pdf(output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
