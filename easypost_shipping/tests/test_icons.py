import json
import xml.etree.ElementTree as ET
from pathlib import Path

from frappe.tests import UnitTestCase

APP = Path(__file__).parent.parent
SPRITE = APP / "public" / "icons.svg"
DOCK = APP / "dock" / "easypost_shipping" / "easypost_shipping.json"
SIDEBAR = APP / "easypost_shipping" / "sidebar" / "easypost_shipping" / "easypost_shipping.json"
SVG = "{http://www.w3.org/2000/svg}"
# Frappe paints a soft symbol with these classes (common/icons.scss).
SOFT_CLASSES = {"soft-icon", "soft-body", "soft-layer", "soft-accent", "soft-accent-line"}


def get_symbols() -> dict[str, ET.Element]:
	return {symbol.get("id"): symbol for symbol in ET.parse(SPRITE).getroot().iter(f"{SVG}symbol")}


class TestIcons(UnitTestCase):
	"""The dock draws a soft icon and the sidebar header a dual-tone icon, as the ERPNext modules do."""

	def test_the_dock_icon_is_a_soft_icon_of_the_sprite(self):
		icon = json.loads(DOCK.read_text())["items"][0]["icon"]

		self.assertTrue(icon.endswith("-soft"), icon)
		self.assertIn(f"icon-{icon}", get_symbols())

	def test_the_header_icon_is_a_dual_tone_icon_of_the_sprite(self):
		icon = json.loads(SIDEBAR.read_text())["header_icon"]

		self.assertTrue(icon.endswith("-duotone"), icon)
		self.assertIn(f"icon-{icon}", get_symbols())

	def test_a_soft_symbol_is_painted_by_the_soft_classes_and_not_by_style(self):
		symbol = get_symbols()["icon-easypost-shipping-soft"]

		self.assertEqual(symbol.get("viewBox"), "0 0 24 24")
		self.assertEqual(symbol.get("class"), "soft-icon")
		for element in symbol.iter():
			for painted in ("style", "fill", "stroke"):
				self.assertIsNone(element.get(painted), f"{element.tag} has {painted}")
			self.assertTrue(set((element.get("class") or "").split()) <= SOFT_CLASSES, element.get("class"))

	def test_a_dual_tone_symbol_fills_from_the_tone_properties_only(self):
		symbol = get_symbols()["icon-easypost-shipping-duotone"]

		self.assertEqual(symbol.get("viewBox"), "0 0 24 24")
		for element in symbol:
			fill = element.get("style")
			self.assertTrue(
				fill.startswith("fill: var(--duotone-light") or fill.startswith("fill: var(--duotone-dark"),
				fill,
			)

	def test_every_symbol_id_has_the_icon_prefix_that_frappe_adds(self):
		for symbol_id in get_symbols():
			self.assertTrue(symbol_id.startswith("icon-easypost-"), symbol_id)
