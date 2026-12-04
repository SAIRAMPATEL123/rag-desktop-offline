#!/usr/bin/env python3
"""
Smoke test for MessageBubble instantiation.
Verifies no exceptions when creating user and assistant bubbles.
"""
import sys
from PyQt6.QtWidgets import QApplication

# Add project root to path
sys.path.insert(0, str(__file__).rsplit('\\', 1)[0])

from desktop_app.ui.chat_widget import MessageBubble

def test_message_bubbles():
    """Test MessageBubble creation for user and assistant"""
    app = QApplication.instance() or QApplication(sys.argv)

    try:
        # Test 1: User bubble with short text
        user_bubble1 = MessageBubble('user', 'hi', max_width=150)
        print("[PASS] User bubble (short text) created successfully")

        # Test 2: User bubble with multi-line text
        long_text = "What is the maximum monthly reimbursement for IT hardware purchases in the organization?"
        user_bubble2 = MessageBubble('user', long_text, max_width=150)
        print("[PASS] User bubble (150-char multi-line) created successfully")

        # Test 3: Assistant bubble
        assistant_bubble = MessageBubble('assistant', "This is a sample response.", max_width=400)
        print("[PASS] Assistant bubble created successfully")

        # Test 4: Assistant bubble with Markdown (no sources for smoke test)
        assistant_md = MessageBubble('assistant', "**Bold** and *italic* text.", max_width=400)
        print("[PASS] Assistant bubble with Markdown created successfully")

        print("\n[SUCCESS] All smoke tests passed!")
        return True

    except Exception as e:
        print(f"\n[FAILED] Smoke test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = test_message_bubbles()
    sys.exit(0 if success else 1)
