import os
from typing import List, Dict, Any
from pathlib import Path
from loguru import logger
from config.config import get_config

class Document:
    """Document object with metadata"""
    def __init__(self, content: str, source: str, doc_type: str, metadata: Dict[str, Any] = None):
        self.content = content
        self.source = source
        self.doc_type = doc_type
        self.metadata = metadata or {}

class DocumentLoader:
    """Load and parse multiple document formats"""
    
    def __init__(self):
        self.config = get_config()
        logger.info("DocumentLoader initialized")
    
    def load_documents(self, path: str) -> List[Document]:
        """Load documents from directory or single file"""
        documents = []
        path_obj = Path(path)
        
        if path_obj.is_file():
            documents.append(self._load_file(path))
        elif path_obj.is_dir():
            for file_path in path_obj.rglob('*'):
                if file_path.is_file() and file_path.suffix.lower() in self.config.supported_formats:
                    try:
                        doc = self._load_file(str(file_path))
                        documents.append(doc)
                    except Exception as e:
                        logger.error(f"Error loading {file_path}: {e}")
        
        logger.info(f"Loaded {len(documents)} documents")
        return documents
    
    def load_file(self, file_path: str) -> Document:
        """
        Load single file based on type (public method for RAG engine)

        Args:
            file_path: Path to file

        Returns:
            Document object with content and metadata
        """
        return self._load_file(file_path)

    def _load_file(self, file_path: str) -> Document:
        """Load single file based on type"""
        file_size = os.path.getsize(file_path)
        if file_size > self.config.max_file_size:
            raise ValueError(
                f"File {file_path} is {file_size / 1024 / 1024:.1f}MB, "
                f"exceeds max {self.config.max_file_size / 1024 / 1024:.1f}MB"
            )

        suffix = Path(file_path).suffix.lower()

        if suffix == '.pdf':
            return self._load_pdf(file_path)
        elif suffix == '.docx':
            return self._load_docx(file_path)
        elif suffix == '.md':
            return self._load_markdown(file_path)
        elif suffix == '.txt':
            return self._load_text(file_path)
        elif suffix == '.html':
            return self._load_html(file_path)
        elif suffix == '.json':
            return self._load_json(file_path)
        elif suffix in ['.xlsx', '.csv']:
            # Spreadsheets are handled separately in RAGEngine.ingest_document()
            # Return a marker document indicating this is a spreadsheet
            return Document(
                content=f"[SPREADSHEET: {Path(file_path).name}]",
                source=file_path,
                doc_type='spreadsheet',
                metadata={'file_path': file_path, 'is_spreadsheet': True}
            )
        else:
            raise ValueError(f"Unsupported file type: {suffix}")
    
    def _load_pdf(self, file_path: str) -> Document:
        """Extract text from PDF with page provenance"""
        try:
            import PyPDF2
            from PyPDF2.errors import PdfReadError

            page_texts = []
            page_count = 0
            empty_page_count = 0

            with open(file_path, 'rb') as pdf_file:
                try:
                    reader = PyPDF2.PdfReader(pdf_file)

                    # Check if PDF is encrypted
                    if reader.is_encrypted:
                        logger.error(f"PDF is encrypted/password-protected: {file_path}")
                        raise ValueError(
                            f"PDF file is encrypted or password-protected: {Path(file_path).name}. "
                            "Please provide an unencrypted version or remove the password."
                        )

                    page_count = len(reader.pages)

                    if page_count == 0:
                        logger.warning(f"PDF has no pages: {file_path}")
                        raise ValueError(f"PDF file contains no pages: {Path(file_path).name}")

                    for page_num, page in enumerate(reader.pages, 1):
                        try:
                            text = page.extract_text()
                        except Exception as extract_error:
                            logger.warning(f"Failed to extract text from page {page_num}: {extract_error}")
                            text = None

                        if text is None or not text.strip():
                            empty_page_count += 1
                            text = f"[Empty/scanned page {page_num} - no text extracted]"

                        text = text.strip()
                        if text:
                            # Mark page boundaries in text
                            page_texts.append(f"[PAGE {page_num}]\n{text}")

                except PdfReadError as pdf_error:
                    logger.error(f"PDF file is corrupted or invalid: {file_path} - {pdf_error}")
                    raise ValueError(
                        f"PDF file is corrupted or invalid: {Path(file_path).name}. "
                        f"Error: {str(pdf_error)}"
                    )

            combined_text = "\n\n".join(page_texts)

            # Warn if more than 50% of pages are empty (likely scanned/image-based PDF)
            warning_message = None
            if page_count > 0 and empty_page_count > page_count * 0.5:
                warning_message = (
                    f"⚠️ Image-based PDF detected: {empty_page_count}/{page_count} pages have no extractable text. "
                    f"This PDF appears to be scanned images. Text search will be limited or ineffective. "
                    f"For better results, convert to text-based PDF using OCR (Optical Character Recognition)."
                )
                logger.warning(
                    f"PDF appears to be image-based/scanned: {file_path} "
                    f"({empty_page_count}/{page_count} pages have no extractable text). "
                    f"Search functionality will be severely limited."
                )

            # If completely empty, raise error
            if empty_page_count == page_count and page_count > 0:
                logger.error(f"PDF contains only images - no text extractable: {file_path}")
                raise ValueError(
                    f"PDF file '{Path(file_path).name}' appears to be entirely image-based with no extractable text. "
                    f"This is likely a scanned document. Please convert to text-based PDF using OCR before uploading."
                )

            logger.info(f"Loaded PDF: {file_path} ({page_count} pages, {empty_page_count} empty)")
            return Document(
                combined_text,
                file_path,
                "pdf",
                {
                    "pages": page_count,
                    "empty_pages": empty_page_count,
                    "likely_scanned": empty_page_count > page_count * 0.5,
                    "page_markers": True,
                    "warning": warning_message  # Add warning to metadata
                }
            )

        except ValueError:
            # Re-raise validation errors (encrypted, corrupted, no pages)
            raise
        except FileNotFoundError:
            logger.error(f"PDF file not found: {file_path}")
            raise ValueError(f"PDF file not found: {file_path}")
        except IOError as io_error:
            logger.error(f"Cannot read PDF file: {file_path} - {io_error}")
            raise ValueError(f"Cannot read PDF file: {Path(file_path).name}. Error: {str(io_error)}")
        except Exception as e:
            logger.error(f"Unexpected error loading PDF {file_path}: {e}")
            raise ValueError(f"Failed to load PDF file: {Path(file_path).name}. Error: {str(e)}")

    def _load_docx(self, file_path: str) -> Document:
        """Load DOCX file"""
        try:
            from docx import Document as DocxDocument

            doc = DocxDocument(file_path)

            # Extract text from all paragraphs
            paragraphs = []
            for paragraph in doc.paragraphs:
                text = paragraph.text.strip()
                if text:  # Only add non-empty paragraphs
                    paragraphs.append(text)

            # Extract text from tables
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells)
                    if row_text.strip():
                        paragraphs.append(row_text)

            content = "\n\n".join(paragraphs)

            if not content.strip():
                logger.warning(f"DOCX file appears empty: {file_path}")
                content = "[Empty DOCX document]"

            logger.info(f"Loaded DOCX: {file_path} ({len(paragraphs)} paragraphs)")
            return Document(content, file_path, "docx", {"paragraph_count": len(paragraphs)})

        except Exception as e:
            logger.error(f"Error loading DOCX {file_path}: {e}")
            raise ValueError(f"Failed to load DOCX file: {str(e)}")

    def _read_text_file_with_encoding_detection(self, file_path: str) -> str:
        """Read text file with automatic encoding detection"""
        # Try UTF-8 first (most common)
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read()
        except UnicodeDecodeError:
            # UTF-8 failed, detect encoding
            logger.info(f"UTF-8 decode failed for {file_path}, detecting encoding...")

            try:
                import chardet

                # Read raw bytes for detection
                with open(file_path, 'rb') as f:
                    raw_data = f.read()

                # Detect encoding
                detected = chardet.detect(raw_data)
                encoding = detected.get('encoding', 'latin-1')
                confidence = detected.get('confidence', 0)

                logger.info(f"Detected encoding: {encoding} (confidence: {confidence:.2f}) for {file_path}")

                # Decode with detected encoding, replace errors
                content = raw_data.decode(encoding, errors='replace')
                return content

            except ImportError:
                # chardet not available, fallback to latin-1
                logger.warning(f"chardet not installed, falling back to latin-1 for {file_path}")
                with open(file_path, 'r', encoding='latin-1', errors='replace') as f:
                    return f.read()
            except Exception as e:
                # Last resort: latin-1 with error replacement
                logger.error(f"Encoding detection failed for {file_path}: {e}, using latin-1")
                with open(file_path, 'r', encoding='latin-1', errors='replace') as f:
                    return f.read()

    def _load_markdown(self, file_path: str) -> Document:
        """Load markdown file with automatic encoding detection"""
        content = self._read_text_file_with_encoding_detection(file_path)
        logger.info(f"Loaded Markdown: {file_path}")
        return Document(content, file_path, "markdown")
    
    def _load_text(self, file_path: str) -> Document:
        """Load plain text file with automatic encoding detection"""
        content = self._read_text_file_with_encoding_detection(file_path)
        logger.info(f"Loaded Text: {file_path}")
        return Document(content, file_path, "text")
    
    def _load_html(self, file_path: str) -> Document:
        """Load HTML file with automatic encoding detection"""
        html_content = self._read_text_file_with_encoding_detection(file_path)

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_content, 'html.parser')
        # Remove script and style elements
        for script in soup(["script", "style"]):
            script.decompose()
        text = soup.get_text(separator='\n', strip=True)
        logger.info(f"Loaded HTML: {file_path}")
        return Document(text, file_path, "html")
    
    def _load_json(self, file_path: str) -> Document:
        """Load JSON file with automatic encoding detection"""
        import json

        # Read JSON with encoding detection
        content_str = self._read_text_file_with_encoding_detection(file_path)

        try:
            data = json.loads(content_str)
            content = json.dumps(data, indent=2, ensure_ascii=False)
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON file {file_path}: {e}")
            raise ValueError(f"Invalid JSON file: {Path(file_path).name}. Error: {str(e)}")

        logger.info(f"Loaded JSON: {file_path}")
        return Document(content, file_path, "json")
    
    def load_from_web(self, url: str) -> Document:
        """Load and parse web content"""
        try:
            import requests
            from bs4 import BeautifulSoup
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Remove script and style elements
            for script in soup(["script", "style"]):
                script.decompose()
            
            text = soup.get_text(separator='\n', strip=True)
            logger.info(f"Loaded web content: {url}")
            return Document(text, url, "web", {"url": url})
        except Exception as e:
            logger.error(f"Error loading web content from {url}: {e}")
            raise
