"""CAD–SAP Link: single entry point for the file-first synchronizer."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))

from sw_sap_link.gui.app import main

if __name__ == '__main__':
    try:
        main()
    except Exception:
        import datetime
        import traceback
        log_path = ROOT / 'error_inicio.log'
        with log_path.open('a', encoding='utf-8') as log:
            log.write('\n===== Error de arranque: ' + datetime.datetime.now().isoformat(timespec='seconds') + ' =====\n')
            traceback.print_exc(file=log)
        raise

