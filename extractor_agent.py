"""
Document Extractor Agent - Uses Azure Document Intelligence to extract markdown from attachments.
Processes various document formats and extracts structured content.
"""

import os
import time
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv

from azure.core.credentials import AzureKeyCredential
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest, AnalyzeResult
from azure.storage.blob import BlobServiceClient
from azure.identity import DefaultAzureCredential

# Load environment variables
load_dotenv()


class DocumentExtractorAgent:
    """
    Document Extractor Agent that uses Azure Document Intelligence
    to extract markdown content from document attachments.
    """

    def __init__(self):
        """Initialize Document Extractor Agent with Azure Document Intelligence."""
        self.doc_intelligence_endpoint = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT")
        self.doc_intelligence_key = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_KEY")
        
        # Azure Blob Storage configuration for reading attachments
        self.storage_connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        self.storage_account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
        self.container_name = os.getenv("AZURE_STORAGE_CONTAINER_NAME", "email-attachments")
        
        # Initialize clients
        self._initialize_document_intelligence_client()
        self._initialize_blob_client()
        
        print(f"✅ Document Extractor Agent initialized")
        print(f"   Document Intelligence endpoint: {self.doc_intelligence_endpoint}")

    def _initialize_document_intelligence_client(self):
        """Initialize Azure Document Intelligence client."""
        if not self.doc_intelligence_endpoint:
            raise ValueError("Missing AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT in environment variables.")
        
        if self.doc_intelligence_key:
            # Use API key authentication
            self.doc_client = DocumentIntelligenceClient(
                endpoint=self.doc_intelligence_endpoint,
                credential=AzureKeyCredential(self.doc_intelligence_key)
            )
        else:
            # Use DefaultAzureCredential
            self.doc_client = DocumentIntelligenceClient(
                endpoint=self.doc_intelligence_endpoint,
                credential=DefaultAzureCredential(
                    exclude_environment_credential=True,
                    exclude_managed_identity_credential=True
                )
            )

    def _initialize_blob_client(self):
        """Initialize Azure Blob Storage client for reading attachments."""
        try:
            if self.storage_connection_string:
                self.blob_service_client = BlobServiceClient.from_connection_string(
                    self.storage_connection_string
                )
            elif self.storage_account_name:
               
                account_url = f"https://{self.storage_account_name}.blob.core.windows.net"
                credential = DefaultAzureCredential()
                
                # Test the credential by attempting to create client
                test_client = BlobServiceClient(
                    account_url=account_url,
                    credential=credential
                )
                
                # Verify connection works
                test_client.get_account_information()
                
                # If successful, use this client
                self.blob_service_client = test_client
                auth_method = "Managed Identity (DefaultAzureCredential)"
                print(f"✅ Blob Storage authenticated via: {auth_method}")
                
            else:
                raise ValueError("Missing Azure Storage configuration")
                
        except Exception as e:
            raise ValueError(f"Failed to initialize Blob Storage client: {e}")

    def extract_document(self, attachment: Dict[str, Any], document_content: Optional[bytes] = None) -> Dict[str, Any]:
        """
        Extract markdown content from a document attachment.
        
        Args:
            attachment: Attachment metadata dictionary with blob_path and/or blob_url
            document_content: Optional document content as bytes (prioritized over URL)
            
        Returns:
            Extraction result dictionary with markdown content
        """
        try:
            filename = attachment.get('filename', 'unknown')
            blob_path = attachment.get('blob_path')
            blob_url = attachment.get('blob_url')
            
            print(f"\n📄 Extracting document: {filename}")
            
            # Check if file type is supported
            if not self._is_supported_document(filename):
                return {
                    "filename": filename,
                    "success": False,
                    "error": f"Unsupported file type",
                    "markdown": None,
                    "file_type": "unsupported"
                }
            
            # Analyze document using Document Intelligence
            # Priority: document_content > download from blob_path > blob_url
            if document_content:
                markdown_content = self._analyze_document_from_bytes(document_content)
            elif blob_path:
                # Download from blob storage and analyze
                document_content = self._download_from_blob(blob_path)
                markdown_content = self._analyze_document_from_bytes(document_content)
            elif blob_url:
                # Fallback to URL (less preferred, may have access issues)
                markdown_content = self._analyze_document_from_url(blob_url)
            else:
                return {
                    "filename": filename,
                    "success": False,
                    "error": "No document source provided (content, blob_path, or blob_url)",
                    "markdown": None
                }
            
            print(f"   ✅ Extracted {len(markdown_content)} characters")
            
            return {
                "filename": filename,
                "success": True,
                "markdown": markdown_content,
                "character_count": len(markdown_content),
                "error": None
            }
            
        except Exception as e:
            print(f"   ❌ Extraction error: {e}")
            return {
                "filename": attachment.get('filename', 'unknown'),
                "success": False,
                "error": str(e),
                "markdown": None
            }

    def _is_supported_document(self, filename: str) -> bool:
        """Check if document type is supported."""
        supported_extensions = [
            '.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt',
            '.jpg', '.jpeg', '.png', '.tiff', '.bmp',
            '.txt', '.html', '.htm'
        ]
        
        filename_lower = filename.lower()
        return any(filename_lower.endswith(ext) for ext in supported_extensions)

    def _download_from_blob(self, blob_path: str) -> bytes:
        """
        Download document content from blob storage.
        
        Args:
            blob_path: Path to blob in container
            
        Returns:
            Document content as bytes
        """
        try:
            blob_client = self.blob_service_client.get_blob_client(
                container=self.container_name,
                blob=blob_path
            )
            
            content = blob_client.download_blob().readall()
            print(f"   📥 Downloaded {len(content)} bytes from blob storage")
            return content
            
        except Exception as e:
            raise Exception(f"Failed to download from blob storage: {e}")

    def _analyze_document_from_bytes(self, document_content: bytes) -> str:
        """
        Analyze document from bytes using Document Intelligence.
        
        Args:
            document_content: Document content as bytes
            
        Returns:
            Markdown content extracted from document
        """
        try:
            # Create the analyze request with bytes source
            analyze_request = AnalyzeDocumentRequest(bytes_source=document_content)
            
            # Start document analysis with the layout model
            poller = self.doc_client.begin_analyze_document(
                "prebuilt-layout",
                analyze_request,
                output_content_format="markdown"
            )
            
            # Wait for analysis to complete
            result: AnalyzeResult = poller.result()
            
            # Extract markdown content
            if hasattr(result, 'content') and result.content:
                return result.content
            
            # Fallback: construct markdown from pages if direct content not available
            markdown_parts = []
            
            if hasattr(result, 'pages') and result.pages:
                for page_num, page in enumerate(result.pages, 1):
                    markdown_parts.append(f"# Page {page_num}\n\n")
                    
                    # Extract lines
                    if hasattr(page, 'lines') and page.lines:
                        for line in page.lines:
                            if hasattr(line, 'content'):
                                markdown_parts.append(line.content + "\n")
                        markdown_parts.append("\n")
            
            # Fallback to paragraphs if available
            if hasattr(result, 'paragraphs') and result.paragraphs:
                for para in result.paragraphs:
                    if hasattr(para, 'content'):
                        # Detect headings by role
                        if hasattr(para, 'role') and para.role in ['title', 'sectionHeading']:
                            markdown_parts.append(f"## {para.content}\n\n")
                        else:
                            markdown_parts.append(f"{para.content}\n\n")
            
            markdown_content = "".join(markdown_parts).strip()
            
            if not markdown_content:
                return "Document analyzed but no text content was extracted."
            
            return markdown_content
            
        except Exception as e:
            raise Exception(f"Document analysis failed: {e}")

    def _analyze_document_from_url(self, document_url: str) -> str:
        """
        Analyze document from URL using Document Intelligence.
        DEPRECATED: Use _analyze_document_from_bytes instead.
        
        Args:
            document_url: Public URL or SAS URL to the document
            
        Returns:
            Markdown content extracted from document
        """
        try:
            # Create the analyze request with URL source
            analyze_request = AnalyzeDocumentRequest(url_source=document_url)
            
            # Start document analysis with the layout model
            poller = self.doc_client.begin_analyze_document(
                "prebuilt-layout",
                analyze_request,
                output_content_format="markdown"
            )
            
            # Wait for analysis to complete
            result: AnalyzeResult = poller.result()
            
            # Extract markdown content
            if hasattr(result, 'content') and result.content:
                return result.content
            
            # Fallback: construct markdown from pages
            markdown_parts = []
            
            if hasattr(result, 'pages') and result.pages:
                for page_num, page in enumerate(result.pages, 1):
                    markdown_parts.append(f"# Page {page_num}\n\n")
                    
                    if hasattr(page, 'lines') and page.lines:
                        for line in page.lines:
                            if hasattr(line, 'content'):
                                markdown_parts.append(line.content + "\n")
                        markdown_parts.append("\n")
            
            if hasattr(result, 'paragraphs') and result.paragraphs:
                for para in result.paragraphs:
                    if hasattr(para, 'content'):
                        if hasattr(para, 'role') and para.role in ['title', 'sectionHeading']:
                            markdown_parts.append(f"## {para.content}\n\n")
                        else:
                            markdown_parts.append(f"{para.content}\n\n")
            
            markdown_content = "".join(markdown_parts).strip()
            
            if not markdown_content:
                return "Document analyzed but no text content was extracted."
            
            return markdown_content
            
        except Exception as e:
            raise Exception(f"Document analysis failed: {e}")

    def extract_batch(self, attachments: List[Dict[str, Any]], documents_content: Optional[List[bytes]] = None) -> List[Dict[str, Any]]:
        """
        Extract markdown from multiple attachments.
        
        Args:
            attachments: List of attachment metadata dictionaries
            documents_content: Optional list of document contents as bytes (parallel to attachments)
            
        Returns:
            List of extraction results
        """
        results = []
        
        print(f"\n📚 Processing {len(attachments)} document(s)...")
        
        for idx, attachment in enumerate(attachments):
            # Get corresponding document content if provided
            doc_content = documents_content[idx] if documents_content and idx < len(documents_content) else None
            
            result = self.extract_document(attachment, document_content=doc_content)
            results.append(result)
            
            # Small delay between requests to avoid rate limiting
            time.sleep(0.5)
        
        # Summary
        successful = sum(1 for r in results if r['success'])
        print(f"\n   ✅ Successfully extracted: {successful}/{len(attachments)} documents")
        
        return results

    def save_markdown(self, extraction_result: Dict[str, Any], output_dir: str = "extracted_documents") -> Optional[str]:
        """
        Save extracted markdown to a file.
        
        Args:
            extraction_result: Result from extract_document
            output_dir: Directory to save markdown files
            
        Returns:
            Path to saved file or None if failed
        """
        if not extraction_result.get('success') or not extraction_result.get('markdown'):
            return None
        
        try:
            # Create output directory
            os.makedirs(output_dir, exist_ok=True)
            
            # Generate filename
            filename = extraction_result['filename']
            base_name = os.path.splitext(filename)[0]
            md_filename = f"{base_name}.md"
            output_path = os.path.join(output_dir, md_filename)
            
            # Write markdown content
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(f"# Extracted from: {filename}\n\n")
                f.write(extraction_result['markdown'])
            
            print(f"   💾 Saved markdown: {output_path}")
            return output_path
            
        except Exception as e:
            print(f"   ⚠️  Error saving markdown: {e}")
            return None


if __name__ == "__main__":
    """Test the Document Extractor Agent."""
    
    # Test with a sample blob URL
    test_attachment = {
        "filename": "test_document.pdf",
        "blob_url": "https://example.blob.core.windows.net/container/document.pdf",
        "blob_path": "test/document.pdf"
    }
    
    try:
        agent = DocumentExtractorAgent()
        
        print("\n🧪 Testing Document Extractor Agent...")
        print("   Note: This test requires a valid blob URL with a document")
        print("   Update test_attachment['blob_url'] with an actual document URL\n")
        
        # Uncomment to test with actual document
        # result = agent.extract_document(test_attachment)
        # 
        # if result['success']:
        #     print(f"\n📄 Extraction Result:")
        #     print(f"   Filename: {result['filename']}")
        #     print(f"   Characters: {result.get('character_count', 0)}")
        #     print(f"\n   Markdown preview:")
        #     print(f"   {result['markdown'][:500]}...")
        #     
        #     # Save to file
        #     agent.save_markdown(result)
        # else:
        #     print(f"\n❌ Extraction failed: {result['error']}")
        
        print("✅ Agent initialized successfully")
        print("   Ready to process documents")
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
