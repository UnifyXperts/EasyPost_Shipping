# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import re
from pathlib import Path

from frappe.tests import UnitTestCase

SCRIPTS = Path(__file__).resolve().parent.parent / "public" / "js"
CALL = re.compile(r"frm\.events\.(\w+)\(")
# A handler is `name: function (frm) {`, `name(frm) {` or `async name(frm) {` at the start of a line.
HANDLER = re.compile(r"^\s+(?:async\s+)?(\w+)\s*(?::\s*(?:async\s+)?function\s*)?\(", re.MULTILINE)


class TestFormScripts(UnitTestCase):
	"""A form script that calls a handler that it does not have stops the whole refresh.

	On 2026-11-19 an edit removed two handlers of shipment.js. The refresh of the Shipment then stopped with
	"frm.events.set_customs_requirements is not a function", and the buttons after that line, Compare Rates
	among them, were not drawn. The unit tests did not see it, because they do not run the browser.
	"""

	def test_every_handler_that_a_script_calls_is_defined_in_it(self):
		for script in sorted(SCRIPTS.glob("*.js")):
			source = script.read_text()
			missing = sorted(set(CALL.findall(source)) - set(HANDLER.findall(source)))
			self.assertEqual(missing, [], f"{script.name} calls handlers that it does not define")

	def test_the_check_finds_a_missing_handler(self):
		source = "frappe.ui.form.on('X', {\n\trefresh(frm) {\n\t\tfrm.events.gone(frm);\n\t\tfrm.events.here(frm);\n\t},\n\there: function (frm) {},\n});"

		self.assertEqual(set(CALL.findall(source)) - set(HANDLER.findall(source)), {"gone"})
