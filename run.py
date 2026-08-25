"""
AI Interview Assistant Launcher
Run this script to start the overlay. It is hidden from meeting screen share.
"""
import sys
import os

# Ensure stdout handles UTF-8 on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

def check_environment():
    try:
        import PyQt6
        import pypdf
        import docx
        import sounddevice
        import numpy
        print("[OK] All required packages are installed.")
        return True
    except ImportError as e:
        print(f"Missing dependency: {e}")
        print("Please install requirements using: uv pip install -r requirements.txt")
        return False

if __name__ == "__main__":
    if check_environment():
        from main_gui import main
        main()
