"""Operate on a record's native Odoo Chatter."""
import json
import re
from pathlib import Path

from .downloads import capture_download
from .errors import ToolError, norm

CHATTER = ".o-mail-Chatter:not(.o-chatter-disabled)"
BODY = ".o-mail-Message-body"
THREAD = ".o-mail-Thread"
SEARCH = ".o-mail-SearchMessageInput"
RESULTS = ".o-mail-SearchMessageResult"
COMPOSER = ".o-mail-Composer"
EDITOR = "textarea.o-mail-Composer-input"
NOTE_BUTTON = ".o-mail-Chatter-logNote"
FILES = ".o-mail-AttachmentBox"
FILE_CARD = ".o-mail-AttachmentContainer"
FILE_TOGGLE = ".o-mail-Chatter-attachFiles"
FOLLOWERS = ".o-mail-Followers-button"


class Chatter:
    def __init__(self, o):
        self.o = o

    def _one(self, selector, root, label):
        items = self.o.visible(selector, root, timeout=2)
        if len(items) != 1:
            raise ToolError(f"Expected one {label}, found {len(items)}.", self.o.diagnose())
        return items[0]

    def _root(self):
        return self._one(CHATTER, self.o.scope(), "active saved record's Chatter")

    def _click(self, target, label):
        o = self.o
        if not target.is_enabled():
            raise ToolError(f"{label} is disabled.", o.diagnose())
        o.shot(label, [target])
        o._click_target(target)
        o.settle()

    def _messages(self, *, search=False, note=None):
        surface = RESULTS if search else THREAD
        kind = ".o-note.position-relative" if note else ":not(.o-note.position-relative)" if note is False else ""
        return self._root().locator(
            f"{surface} .o-mail-Message[data-persistent]:not([data-persistent=false]) "
            f"{BODY}{kind}:not(:has({COMPOSER})):visible")

    def messages(self, *, search=False):
        """Read visible message bodies in the current thread or its search results."""
        return [norm(text) for text in self._messages(search=search).all_inner_texts()]

    def _matching(self, text, *, search=False, note=None, exact=False):
        words = norm(text).split()
        if not words:
            raise ToolError("Provide distinctive Chatter text.")
        pattern = r"\s+".join(map(re.escape, words))
        if exact:
            pattern = rf"^\s*{pattern}\s*$"
        return self._messages(search=search, note=note).filter(has_text=re.compile(pattern, re.I))

    def log_note(self, text):
        """Post plain text through the active record's Log note composer."""
        o = self.o
        root = self._root()
        matches = self._matching(text, note=True, exact=True)
        previous = matches.count()
        toggle = self._one(NOTE_BUTTON, root, "Log note button")
        existing = o.visible(f".o-mail-Chatter-top {EDITOR}", root, timeout=0)
        note_open = "active" in (toggle.get_attribute("class") or "").split()
        drafts = [norm(editor.input_value()) for editor in existing]
        if any(draft and (not note_open or draft != norm(text)) for draft in drafts):
            raise ToolError("Finish the existing Chatter draft before logging a note.", o.diagnose())
        if not note_open:
            self._click(toggle, "Open Log note")
        composer = self._one(f".o-mail-Chatter-top {COMPOSER}", root, "top note composer")
        self._one(EDITOR, composer, "note editor").fill(str(text), timeout=3000)
        self._click(self._one(".o-mail-Composer-send", composer, "Log note submit button"), "Log internal note")
        matches.nth(previous).wait_for(state="visible", timeout=5000)

    def edit_note(self, original, text):
        """Edit one uniquely identified internal note using its own message actions."""
        o = self.o
        targets = self._matching(original, note=True)
        if not norm(text) or targets.count() != 1:
            raise ToolError("Editing requires a single matching note and nonempty replacement text.", o.diagnose())
        if norm(original) == norm(text):
            return
        root = self._root()
        editing = f"{THREAD} {BODY}.o-note {COMPOSER}"
        if o.visible(editing, root, timeout=0):
            raise ToolError("Finish the active note edit first.", o.diagnose())
        message = targets.first.locator("xpath=ancestor::div[contains(@class, 'o-mail-Message position-relative')][1]")
        message.hover(timeout=3000)
        edit = o.visible('button[name="edit"]', message, timeout=0)
        if not edit:
            more = self._one('button[name^="more-action:"]', message, "note action menu button")
            o._click_target(more)
            menu = self._one(".o-mail-Message-moreMenu", o.page, "note action menu")
            edit = o.visible('[name="edit"]', menu, timeout=0)
        if len(edit) != 1:
            raise ToolError("Odoo did not offer a unique Edit action on the selected note.", o.diagnose())
        self._click(edit[0], "Edit internal note")
        composer = self._one(editing, root, "note edit composer")
        self._one(EDITOR, composer, "note edit input").fill(str(text), timeout=3000)
        save = self._one('button[data-type="save"], button[name="send-message"]', composer, "Save editing control")
        self._click(save, "Save internal note edit")
        root.locator(editing).wait_for(state="hidden", timeout=5000)
        self._matching(text, note=True).first.wait_for(state="visible", timeout=5000)

    def search(self, text, *, filter_label=None):
        """Search the saved record's message history and return the rendered page."""
        if not norm(text):
            raise ToolError("Provide a Chatter search term.")
        o = self.o
        root = self._root()
        if not o.visible(SEARCH, root, timeout=0):
            button = self._one('button[aria-label="Search Messages"]', root, "Search Messages button")
            self._click(button, "Open Chatter search")
        editor = self._one(f"{SEARCH} input[role=searchbox]", root, "Chatter search box")
        editor.fill(str(text), timeout=3000)
        button = self._search_button(root, filter_label)
        with o.page.expect_response(lambda response: response.url.split("?")[0].endswith("/mail/thread/messages"),
                                    timeout=5000):
            self._click(button, f"Search Chatter for {text}")
        root.locator(f'{SEARCH} [aria-label="Search in progress"]').wait_for(state="hidden", timeout=5000)
        self._one(RESULTS, root, "Chatter search results")
        return self.messages(search=True)

    def _search_button(self, root, filter_label):
        o = self.o
        if filter_label is None:
            return self._one(f'{SEARCH} button[aria-label="Search button"]', root, "Chatter search submit button")
        toggle = self._one(f'{SEARCH} button[aria-label="Filter Messages"]', root, "Chatter message filter control")
        if toggle.get_attribute("aria-expanded") != "true":
            o._click_target(toggle)
        menu = self._one(".o-dropdown--menu:has(input[type=radio])", o.page, "Chatter message filter menu")
        options = [item for item in o.visible('[role="menuitem"]:has(input[type=radio])', menu, timeout=0)
                   if norm(item.inner_text()).casefold() == norm(filter_label).casefold()]
        if len(options) != 1:
            raise ToolError(f"Expected one visible Chatter filter {filter_label!r}, found {len(options)}.", o.diagnose())
        if not options[0].locator('input[type="radio"]').is_checked():
            # Selecting a different filter already submits the current search term.
            return options[0]
        o._click_target(toggle)
        return self._one(f'{SEARCH} button[aria-label="Search button"]', root, "Chatter search submit button")

    def close_search(self):
        """Close the Chatter search and return to the ordinary message history."""
        root = self._root()
        if self.o.visible(SEARCH, root, timeout=0):
            button = self._one(f'{SEARCH} button[aria-label="Close button"]', root, "Close Chatter search button")
            self._click(button, "Close Chatter search")
            root.locator(SEARCH).wait_for(state="hidden", timeout=3000)

    def jump_to_message(self, text):
        """Jump from one uniquely matching search result to its original message."""
        results = self._matching(text, search=True)
        if results.count() != 1:
            raise ToolError(f"Expected one search result for {text!r}, found {results.count()}.", self.o.diagnose())
        card = results.first.locator("xpath=ancestor::div[contains(@class, 'card-body')][1]")
        jump = self._one(".o-mail-MessageCard-jump", card, "search result Jump button")
        self._click(jump, "Jump to original Chatter message")
        self._matching(text).first.wait_for(state="visible", timeout=5000)

    def _file_panel(self, *, wait_for_files=False):
        o = self.o
        root = self._root()
        panel = root.locator(f"{FILES}:visible")
        if not panel.count():
            if wait_for_files:
                o.visible(f"{FILE_TOGGLE}:has(sup)", root, timeout=3)
            button = self._one(FILE_TOGGLE, root, "Chatter attachment button")
            # An empty Chatter uses this button to open the OS file chooser.
            if not button.locator("sup").count():
                return None
            self._click(button, "Show Chatter attachments")
            panel.wait_for(state="visible", timeout=3000)
        return panel

    def attachments(self):
        """List file names displayed in the saved record's attachment panel."""
        panel = self._file_panel()
        if panel is None:
            return []
        return panel.locator(f"{FILE_CARD}:visible").evaluate_all(
            "cards => cards.map(card => card.getAttribute('aria-label'))")

    def _wait_attachment_count(self, count):
        from playwright.sync_api import expect

        badge = self._root().locator(f"{FILE_TOGGLE}:visible sup")
        try:
            if count:
                expect(badge).to_have_text(str(count), timeout=3000)
            else:
                expect(badge).to_have_count(0, timeout=3000)
        except AssertionError:
            pass  # The caller captures the actual names as assertion evidence.

    def upload(self, files):
        """Upload one or more files to the saved record through Chatter."""
        o = self.o
        root = self._root()
        files = [files] if isinstance(files, (str, Path)) else list(files)
        names = [Path(file).name for file in files]
        if not names or len(set(names)) != len(names) or set(names) & set(self.attachments()):
            raise ToolError("Choose one or more files with distinct, unused Chatter filenames.", o.diagnose())
        uploader = root.locator('input[type=file].o-mail-Chatter-fileUploader')
        if uploader.count() != 1:
            raise ToolError("Chatter has no unique attachment uploader.", o.diagnose())
        o.shot("Upload files to Chatter", [root])
        uploader.set_input_files([str(file) for file in files], timeout=3000)
        for name in names:
            card = root.locator(f"{FILES} {FILE_CARD}[aria-label={json.dumps(name)}]:not(.o-isUploading)")
            card.wait_for(state="visible", timeout=10000)
        o.settle()

    def _attachment(self, name):
        panel = self._file_panel(wait_for_files=True)
        if panel is None:
            raise ToolError("This record has no Chatter attachments.", self.o.diagnose())
        return self._one(f"{FILE_CARD}[aria-label={json.dumps(name)}]", panel, f"attachment {name!r}")

    def download(self, name):
        """Download the named record attachment through its own button."""
        card = self._attachment(name)
        card.hover(timeout=3000)
        button = self._one('button[title="Download"]', card, f"Download button for {name!r}")
        return capture_download(self.o, button, f"Download Chatter attachment {name}")

    def remove_attachment(self, name):
        """Open the native removal confirmation for the named attachment."""
        card = self._attachment(name)
        card.hover(timeout=3000)
        button = self._one("button.o-mail-Attachment-unlink", card, f"Remove button for {name!r}")
        self._click(button, f"Review removal of Chatter attachment {name}")
        if norm(name) not in self.o.dialog.text():
            raise ToolError("The attachment confirmation does not name the selected file.", self.o.diagnose())

    def following(self):
        """Read whether the signed-in user follows the current record."""
        button = self._one(f"{FOLLOWERS}:enabled", self._root(), "loaded Followers button")
        return "active" in (button.get_attribute("class") or "").split()

    def follow(self, *, enabled=True):
        """Follow or unfollow the current record as the signed-in user."""
        if self.following() == enabled:
            return
        o = self.o
        root = self._root()
        toggle = self._one(FOLLOWERS, root, "Followers button")
        if toggle.get_attribute("aria-expanded") != "true":
            self._click(toggle, "Open Chatter followers")
        menu = self._one(".o-mail-Followers-dropdown", o.page, "Followers dropdown")
        selector = ".o-mail-FollowerList-followBtn" if enabled else ".o-mail-FollowerList-unfollow"
        self._click(self._one(selector, menu, "self-subscription control"), "Follow record" if enabled else "Unfollow record")
        state = ".active" if enabled else ":not(.active)"
        root.locator(f"{FOLLOWERS}{state}").wait_for(state="visible", timeout=5000)
