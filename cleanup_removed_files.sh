#!/bin/bash
set -euo pipefail

# Remove the obsolete Excel parser from upgrades of earlier versions.
rm -f services/excel_import.py

echo "Старый модуль Excel-импорта удалён (если он существовал)."
