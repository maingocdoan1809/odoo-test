"""More than one browser tab, and more than one signed-in account, inside one case."""
from . import js
from .errors import ToolError
from .locale import as_profile


class Identity:
    """Mixed into Odoo. Tab 1 and the account the browser was opened with are home: every new case starts there."""
    _windows, _account = None, None

    def window(self, number):
        """Show tab `number`. The tab right after the last one is opened on the screen now shown."""
        windows = self._windows = self._windows or [self.page]
        if not 1 <= number <= len(windows) + 1:
            raise ToolError(f"Tab {number} does not exist: there are {len(windows)}.")
        if number > len(windows):
            page = self.page.context.new_page()
            page.set_default_timeout(10000)
            page.add_init_script(js.PENDING_HOOK)
            page.goto(self.page.url, wait_until="domcontentloaded", timeout=45000)
            windows.append(page)
        self.page = windows[number - 1]
        self.page.bring_to_front()
        self.settle()
        self._sync_model()
        return len(windows)

    def account(self, profile):
        """Sign in as another profile of the workspace in its own browser context, or return to the first account."""
        if profile == self.profile:
            return profile
        self._leave_account()                                   # self.profile is the first account again
        if profile != self.profile:
            context = as_profile(self, profile)
            context.__enter__()
            self._account, self._windows = (context, self._windows), None
        return profile

    def _leave_account(self):
        if self._account:
            context, windows = self._account
            self._account = None
            context.__exit__(None, None, None)
            self._windows = windows

    def home_identity(self):
        """Back to the first account and its first tab, closing the others."""
        self._leave_account()
        if self._windows:
            self.page = self._windows[0]
            for page in self._windows[1:]:
                page.close()
            self._windows = None
