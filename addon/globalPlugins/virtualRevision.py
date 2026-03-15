# Virtual Revision NVDA plugin
#Copyright (C) 2012-2020 Rui Batista and contributors
#Copyright (C) 2021-2023 Rui Fontes, Rui Batista and contributors
#This file is covered by the GNU General Public License.
#See the file COPYING for more details.

import re
import wx
import gui
import globalPluginHandler
import globalVars
import api
import textInfos
import ui
import scriptHandler
import addonHandler
addonHandler.initTranslation()

# UI element names from scrollbars and system controls that should be filtered
_UI_NOISE = frozenset({
	"Vertical Small Decrease", "Vertical Large Decrease",
	"Vertical Large Increase", "Vertical Small Increase",
	"Vertical Thumb",
	"Horizontal Small Decrease", "Horizontal Large Decrease",
	"Horizontal Large Increase", "Horizontal Small Increase",
	"Horizontal Thumb",
	"System",
})

# Box-drawing and decorative characters
_DECORATIVE_RE = re.compile(r'^[\s\u2500-\u257F\u2580-\u259F\u2550-\u256C\-=_~*#+]+$')


def _cleanText(text):
	"""Clean up captured text for readable virtual review output."""
	lines = text.split('\n')
	cleaned = []
	for line in lines:
		# Strip trailing whitespace (terminal padding)
		line = line.rstrip()
		# Skip lines that are purely decorative (box-drawing, dashes, etc.)
		if line and _DECORATIVE_RE.match(line):
			continue
		# Skip known UI element noise
		if line.strip() in _UI_NOISE:
			continue
		cleaned.append(line)
	# Collapse runs of 3+ blank lines down to 1
	result = []
	blankCount = 0
	for line in cleaned:
		if line == '':
			blankCount += 1
			if blankCount <= 1:
				result.append(line)
		else:
			blankCount = 0
			result.append(line)
	# Strip leading/trailing blank lines
	text = '\n'.join(result).strip()
	return text


class VirtualReviewDialog(wx.Dialog):
	"""Plain text review dialog — no virtual buffer overhead."""

	def __init__(self, parent, title, text):
		super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
		sizer = wx.BoxSizer(wx.VERTICAL)
		self.textCtrl = wx.TextCtrl(self, value=text, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.TE_DONTWRAP)
		self.textCtrl.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
		sizer.Add(self.textCtrl, proportion=1, flag=wx.EXPAND | wx.ALL, border=5)
		self.SetSizer(sizer)
		self.SetSize(800, 600)
		self.CenterOnScreen()
		self.textCtrl.SetInsertionPoint(0)
		self.textCtrl.SetFocus()

	def onKeyDown(self, event):
		if event.GetKeyCode() == wx.WXK_ESCAPE:
			self.Close()
		else:
			event.Skip()


def _showReviewDialog(text, title):
	"""Show the review dialog on the GUI thread."""
	gui.mainFrame.prePopup()
	dlg = VirtualReviewDialog(gui.mainFrame, title, text)
	dlg.Show()
	gui.mainFrame.postPopup()


try:
	from globalCommands import SCRCAT_TEXTREVIEW
except:
	SCRCAT_TEXTREVIEW = None

def obtainUWPWindowText():
	foreground = api.getForegroundObject()
	desktop = api.getDesktopObject()
	uwpTextList = [foreground.name]
	curObject=foreground.firstChild
	while curObject:
		if curObject.name is not None and curObject.name not in _UI_NOISE: uwpTextList.append(curObject.name)
		if hasattr(curObject, "UIAElement") and curObject.UIAElement and curObject.UIAElement.currentClassName == "TermControl":
			info = curObject.makeTextInfo(textInfos.POSITION_FIRST)
			info.expand(textInfos.UNIT_STORY)
			text = info.clipboardText.rstrip()
			uwpTextList.append(text)
		if curObject.simpleFirstChild:
			curObject=curObject.simpleFirstChild
			continue
		if curObject.simpleNext:
			curObject=curObject.simpleNext
			continue
		if curObject.simpleParent:
			parent=curObject.simpleParent
			# As long as one is on current foreground object...
			# Stay within the current top-level window.
			if parent.simpleParent == desktop:
				break
			while parent and not parent.simpleNext:
				parent=parent.simpleParent
			# But sometimes, the top-level window has no sibling at all (such is the case in Windows 10 Start menu).
			try:
				curObject=parent.simpleNext
			except AttributeError:
				continue
	if hasattr(foreground, "UIAElement") and foreground.UIAElement and foreground.UIAElement.currentClassName == "TermControl":
		info = foreground.makeTextInfo(textInfos.POSITION_FIRST)
		info.expand(textInfos.UNIT_STORY)
		text = info.clipboardText.rstrip()
		uwpTextList.append(text)
	return uwpTextList

class GlobalPlugin(globalPluginHandler.GlobalPlugin):

	scriptCategory = SCRCAT_TEXTREVIEW

	@scriptHandler.script(
		# Translators: Message presented in input help mode.
		description=_("Opens a window containing the text of the currently focused window for easy review."),
		gesture="kb:nvda+control+w"
	)
	def script_virtualWindowReview(self, gesture):
		# Find the first focus ancestor that have any display text, according to the display model
		# This must be the root application window, or something close to that.
		# In case of universal apps, traverse child elements.
		text = None
		obj = api.getFocusObject()
		# Because it may take a while to iterate through elements, play abeep to alert users of this fact and the fact it's a UWP screen.
		if obj.windowClassName.startswith(("Windows.UI.Core", "Windows.UI.Input.InputSite")):
			text = "\n".join(obtainUWPWindowText())
		else:
			root = None
			for ancestor in api.getFocusAncestors():
				if ancestor.appModule and ancestor.displayText:
					root = ancestor
					break
			if root:
				info = root.makeTextInfo(textInfos.POSITION_FIRST)
				# sys.maxint is gone in Python 3 as integer bit width can grow arbitrarily.
				# Use the static value (0x7fffffff or (2^31)-1) directly.
				info.move(textInfos.UNIT_LINE, 0x7fffffff, endPoint="end")
				text = info.clipboardText.replace("\0", " ")
			if obj.windowClassName == u'ConsoleWindowClass':
				info = obj.makeTextInfo(textInfos.POSITION_FIRST)
				info.expand(textInfos.UNIT_STORY)
				text = info.clipboardText.rstrip()
		if text:
			text = _cleanText(text)
			name = api.getForegroundObject().name
			if name in (None, ""):
				# Translators: The title of the virtual review window when the foreground window has no name, commonly seen when all windows are minimized.
				name = _("No title")
			# Translators: Title of the window shown for reading text on screen via a window.
			title = _("Virtual review: {screenName}").format(screenName=name)
			wx.CallAfter(_showReviewDialog, text, title)
		else:
			# Translator: Message shown when no text can be virtualized.
			ui.message(_("No text to display"))


# Avoid use on secure screens
if globalVars.appArgs.secure:
	# Override the global plugin to disable it.
	GlobalPlugin = globalPluginHandler.GlobalPlugin
