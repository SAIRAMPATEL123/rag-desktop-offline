"""
One-Time Local Model Setup Script

IMPORTANT: Run this ONCE on a development machine with internet access.
This script downloads models to the local filesystem.
The desktop app will load these models offline (no downloads at runtime).

Usage:
    python scripts/setup_local_models.py

Models Downloaded:
    1. LLM: Qwen2.5-0.5B-Instruct-Q4_K_M.gguf (~380 MB)
       - Location: ./models/Qwen2.5-0.5B-Instruct-Q4_K_M.gguf
       - Source: HuggingFace (Qwen/Qwen2.5-0.5B-Instruct-GGUF)

    2. Embeddings: BAAI/bge-small-en-v1.5 (ONNX, ~30 MB)
       - Location: ./models/fastembed/
       - Source: Fastembed registry

After running this script, the desktop app will work 100% offline.
"""
import os
import sys
from pathlib import Path

# Navigate to project root
PROJECT_ROOT = Path(__file__).parent.parent
MODELS_DIR = PROJECT_ROOT / "models"
FASTEMBED_CACHE_DIR = MODELS_DIR / "fastembed"

# Model configurations
LLM_MODEL = {
    "name": "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
    "repo_id": "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
    "filename": "qwen2.5-0.5b-instruct-q4_k_m.gguf",  # Note: lowercase in HF repo
    "size_mb": 380,
    "url": "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf"
}

EMBEDDING_MODEL = {
    "name": "BAAI/bge-small-en-v1.5",
    "size_mb": 30,
}


def print_header(text):
    """Print formatted header"""
    print("\n" + "=" * 70)
    print(f"  {text}")
    print("=" * 70)


def download_llm_model():
    """Download LLM GGUF model from HuggingFace"""
    print_header("STEP 1: Download LLM Model (GGUF)")

    # Create models directory
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    llm_path = MODELS_DIR / LLM_MODEL["name"]

    # Check if already exists
    if llm_path.exists():
        file_size_mb = llm_path.stat().st_size / (1024 * 1024)
        print(f"[OK] LLM model already exists: {llm_path}")
        print(f"     Size: {file_size_mb:.1f} MB")
        return True

    print(f"[INFO] Downloading: {LLM_MODEL['name']} (~{LLM_MODEL['size_mb']} MB)")
    print(f"       From: {LLM_MODEL['url']}")
    print(f"       To: {llm_path}")
    print("\n       This may take several minutes...")

    try:
        # Option 1: Use huggingface_hub (recommended)
        try:
            from huggingface_hub import hf_hub_download

            print("[INFO] Using huggingface_hub for download...")

            downloaded_path = hf_hub_download(
                repo_id=LLM_MODEL["repo_id"],
                filename=LLM_MODEL["filename"],
                local_dir=MODELS_DIR,
                local_dir_use_symlinks=False
            )

            # Rename to expected filename (HF uses lowercase)
            downloaded_file = MODELS_DIR / LLM_MODEL["filename"]
            if downloaded_file.exists() and not llm_path.exists():
                downloaded_file.rename(llm_path)

            file_size_mb = llm_path.stat().st_size / (1024 * 1024)
            print(f"[OK] Downloaded: {llm_path}")
            print(f"     Size: {file_size_mb:.1f} MB")
            return True

        except ImportError:
            # Option 2: Fallback to requests
            print("[WARN] huggingface_hub not installed, trying requests...")
            import requests

            response = requests.get(LLM_MODEL["url"], stream=True)
            response.raise_for_status()

            total_size = int(response.headers.get('content-length', 0))

            with open(llm_path, 'wb') as f:
                downloaded = 0
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        # Progress indicator
                        if total_size > 0:
                            progress = (downloaded / total_size) * 100
                            print(f"\r       Progress: {progress:.1f}%", end='', flush=True)

            print()  # New line after progress
            file_size_mb = llm_path.stat().st_size / (1024 * 1024)
            print(f"[OK] Downloaded: {llm_path}")
            print(f"     Size: {file_size_mb:.1f} MB")
            return True

    except Exception as e:
        print(f"[ERROR] Failed to download LLM model: {e}")
        print("\n[MANUAL DOWNLOAD INSTRUCTIONS]")
        print(f"1. Download from: {LLM_MODEL['url']}")
        print(f"2. Save as: {llm_path}")
        print(f"3. Rename file to: {LLM_MODEL['name']}")
        return False


def download_embedding_model():
    """Download embedding model using fastembed"""
    print_header("STEP 2: Download Embedding Model (ONNX)")

    # Create fastembed cache directory
    FASTEMBED_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Downloading: {EMBEDDING_MODEL['name']} (~{EMBEDDING_MODEL['size_mb']} MB)")
    print(f"       To: {FASTEMBED_CACHE_DIR}")

    try:
        from fastembed import TextEmbedding

        print("[INFO] Using fastembed for download...")

        # This will download the model to cache_dir if not present
        model = TextEmbedding(
            model_name=EMBEDDING_MODEL["name"],
            cache_dir=str(FASTEMBED_CACHE_DIR)
        )

        # Test embedding to verify
        test_embedding = list(model.embed(["test"]))[0]
        embedding_dim = len(test_embedding)

        print(f"[OK] Downloaded and verified: {EMBEDDING_MODEL['name']}")
        print(f"     Dimension: {embedding_dim}")
        print(f"     Cache: {FASTEMBED_CACHE_DIR}")

        return True

    except ImportError:
        print("[ERROR] fastembed not installed!")
        print("\n[INSTALL INSTRUCTIONS]")
        print("1. pip install fastembed")
        print("2. Re-run this script")
        return False

    except Exception as e:
        print(f"[ERROR] Failed to download embedding model: {e}")
        print("\n[MANUAL DOWNLOAD INSTRUCTIONS]")
        print(f"1. pip install fastembed")
        print(f"2. Run: python -c \"from fastembed import TextEmbedding; "
              f"TextEmbedding(model_name='{EMBEDDING_MODEL['name']}', "
              f"cache_dir='{FASTEMBED_CACHE_DIR}')\"")
        return False


def verify_models():
    """Verify that models are present and accessible"""
    print_header("STEP 3: Verify Models")

    llm_path = MODELS_DIR / LLM_MODEL["name"]
    success = True

    # Check LLM model
    if llm_path.exists():
        file_size_mb = llm_path.stat().st_size / (1024 * 1024)
        print(f"[OK] LLM Model: {llm_path}")
        print(f"     Size: {file_size_mb:.1f} MB")
    else:
        print(f"[ERROR] LLM Model NOT FOUND: {llm_path}")
        success = False

    # Check embedding model (fastembed has complex directory structure)
    if FASTEMBED_CACHE_DIR.exists():
        # Check if any files exist in cache
        cache_files = list(FASTEMBED_CACHE_DIR.rglob("*.onnx"))
        if cache_files:
            print(f"[OK] Embedding Model: {FASTEMBED_CACHE_DIR}")
            print(f"     Files: {len(cache_files)} ONNX files found")
        else:
            print(f"[WARN] Embedding cache exists but no ONNX files found")
            print(f"       Cache: {FASTEMBED_CACHE_DIR}")
            success = False
    else:
        print(f"[ERROR] Embedding Model Cache NOT FOUND: {FASTEMBED_CACHE_DIR}")
        success = False

    return success


def main():
    """Main setup script"""
    print("\n" + "=" * 70)
    print("  RAG Desktop - Local Model Setup Script")
    print("  One-time download (requires internet connection)")
    print("=" * 70)

    print(f"\n[INFO] Project root: {PROJECT_ROOT}")
    print(f"[INFO] Models directory: {MODELS_DIR}")

    # Step 1: Download LLM
    llm_success = download_llm_model()

    # Step 2: Download Embeddings
    embedding_success = download_embedding_model()

    # Step 3: Verify
    verify_success = verify_models()

    # Summary
    print_header("SETUP SUMMARY")

    if llm_success and embedding_success and verify_success:
        print("[SUCCESS] All models downloaded and verified!")
        print("\nNext steps:")
        print("1. cd desktop-app")
        print("2. python main.py")
        print("\nThe desktop app will now work 100% offline.")
        return 0
    else:
        print("[ERROR] Some models failed to download.")
        print("\nPlease check the error messages above and follow manual download instructions.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
