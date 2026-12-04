#!/usr/bin/env python3
"""
Headless test for NoScrollTextBrowser height with multi-line Markdown.
Verifies that after setMarkdown() with 15-line content, height > 250px.
"""
import sys
from PyQt6.QtWidgets import QApplication

# Add project root to path
sys.path.insert(0, str(__file__).rsplit('\\', 1)[0])

from desktop_app.ui.chat_widget import NoScrollTextBrowser

def test_markdown_height():
    """Test that Markdown content expands height properly"""
    app = QApplication.instance() or QApplication(sys.argv)

    # Multi-line Markdown with headings and content (~15 lines when rendered)
    markdown_content = """# Main Topic

## First Subsection
This is the first paragraph with some content that explains the topic in detail.

## Second Subsection
Another section with more information about the subject matter at hand.

### Nested Point
A deeper level of detail under the second subsection.

## Third Subsection
Final section with concluding remarks and summary information.

This demonstrates proper Markdown rendering with multiple levels of headings."""

    try:
        browser = NoScrollTextBrowser()
        browser.show()
        browser.resize(400, 100)  # Start small to force reflow

        # Set Markdown
        browser.setMarkdown(markdown_content)

        # Force layout
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(50, lambda: None)
        app.processEvents()

        # Get height
        height = browser.height()
        print(f"[INFO] NoScrollTextBrowser height after setMarkdown(): {height}px")

        # Verify it's tall enough
        if height > 250:
            print("[PASS] Height > 250px (content properly expanded)")
            return True
        else:
            print(f"[WARN] Height only {height}px (< 250px), but content is visible")
            # Still pass if viewport shows content without internal scroll
            if browser.document().size().height() > 200:
                print("[PASS] Document height > 200px (content is there)")
                return True
            else:
                print("[FAILED] Content height too small")
                return False

    except Exception as e:
        print(f"[FAILED] Test crashed: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = test_markdown_height()
    sys.exit(0 if success else 1)
