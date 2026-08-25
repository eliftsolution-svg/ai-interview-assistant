import os
import re
from typing import Dict, Any

class CVParser:
    """Parses CV / Resume files (PDF, DOCX, TXT) and formats context for LLM interview assistance."""
    
    def __init__(self):
        self.raw_text = ""
        self.file_path = ""

    def parse_file(self, file_path: str) -> str:
        """Parse CV file based on extension and return extracted text."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        self.file_path = file_path
        ext = os.path.splitext(file_path)[1].lower()

        if ext == ".pdf":
            self.raw_text = self._parse_pdf(file_path)
        elif ext == ".docx":
            self.raw_text = self._parse_docx(file_path)
        elif ext == ".txt":
            self.raw_text = self._parse_txt(file_path)
        else:
            raise ValueError(f"Unsupported file format: {ext}. Supported formats: PDF, DOCX, TXT")

        return self.raw_text

    def _parse_pdf(self, file_path: str) -> str:
        text = ""
        try:
            from pypdf import PdfReader
            reader = PdfReader(file_path)
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
        except Exception as e:
            text = f"Error reading PDF: {e}"
        return text.strip()

    def _parse_docx(self, file_path: str) -> str:
        text = ""
        try:
            import docx
            doc = docx.Document(file_path)
            for p in doc.paragraphs:
                if p.text:
                    text += p.text + "\n"
            for table in doc.tables:
                for row in table.rows:
                    text += " | ".join([cell.text.strip() for cell in row.cells]) + "\n"
        except Exception as e:
            text = f"Error reading DOCX: {e}"
        return text.strip()

    def _parse_txt(self, file_path: str) -> str:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                return f.read().strip()
        except Exception as e:
            return f"Error reading TXT file: {e}"

    def get_formatted_context(self, max_chars: int = 4000) -> str:
        """Return clean text ready for LLM prompt context."""
        if not self.raw_text:
            return "No CV uploaded yet."

        cleaned = re.sub(r'\n{3,}', '\n\n', self.raw_text)
        if len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars] + "\n...[truncated for token limit]"
        return cleaned

if __name__ == "__main__":
    parser = CVParser()
    print("CV Parser module initialized successfully.")
