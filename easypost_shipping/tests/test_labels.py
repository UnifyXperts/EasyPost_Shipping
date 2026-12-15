import io
import re
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from PIL import Image

from easypost_shipping.easypost_shipping import labels
from easypost_shipping.tests.test_shipping import make_shipment
from easypost_shipping.tests.utils import mock_response, patch_easypost

POINTS_PER_INCH = 72


def png(width: int, height: int) -> Image.Image:
	buffer = io.BytesIO()
	Image.new("RGBA", (width, height), "white").save(buffer, "PNG")
	return Image.open(io.BytesIO(buffer.getvalue()))


def page_sizes(pdf: bytes) -> list[tuple[float, float]]:
	"""(width, height) of each PDF page, in inches."""
	boxes = re.findall(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", pdf)
	return [(round(float(w) / POINTS_PER_INCH, 2), round(float(h) / POINTS_PER_INCH, 2)) for w, h in boxes]


class TestLabelPdf(UnitTestCase):
	def test_every_page_is_the_label_size(self):
		pdf = labels.make_label_pdf([png(1200, 1800), png(800, 1200)], (4, 6))

		self.assertTrue(pdf.startswith(b"%PDF"))
		self.assertEqual(page_sizes(pdf), [(4, 6), (4, 6)])

	def test_landscape_label_is_turned_onto_a_portrait_page(self):
		self.assertEqual(labels.upright(png(1800, 1200), (4, 6)).size, (1200, 1800))
		self.assertEqual(labels.upright(png(1200, 1800), (4, 6)).size, (1200, 1800))

	def test_page_size_reads_the_setting(self):
		self.assertEqual(labels.page_size("4x6"), (4, 6))
		self.assertEqual(labels.page_size("8.5x11"), (8.5, 11))


class TestDownloadShippingLabel(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_labels_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_labels_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		settings = frappe.get_single("EasyPost Settings")
		settings.update(
			{"enabled": 1, "use_test_environment": 1, "test_api_key": "EZTK_test", "label_size": "4x6"}
		)
		with patch_easypost(mock_response(200)):
			settings.save()

		self.shipment = make_shipment()
		self.shipment.db_set({"service_provider": "EasyPost", "shipment_id": "order_test_1"})

	def test_two_parcel_labels_become_one_pdf_with_two_pages(self):
		urls = ["https://labels.test/1.png", "https://labels.test/2.png"]
		with self.patch_labels(urls, png_bytes(1200, 1800)) as download:
			labels.download_shipping_label(self.shipment.name)

		response = frappe.local.response
		self.assertEqual(response.type, "pdf")
		self.assertEqual(response.filename, f"{self.shipment.name}-labels.pdf")
		self.assertEqual(page_sizes(response.filecontent), [(4, 6), (4, 6)])
		self.assertEqual([call.args[0] for call in download.call_args_list], urls)

	def test_a_pdf_label_is_refused(self):
		with self.patch_labels(["https://labels.test/1.pdf"], b"%PDF-1.4 not an image"):
			self.assertRaisesRegex(
				frappe.ValidationError, "not a PNG", labels.download_shipping_label, self.shipment.name
			)

	def test_insecure_label_address_is_refused(self):
		with self.patch_labels(["http://labels.test/1.png"], png_bytes(1200, 1800)) as download:
			self.assertRaises(frappe.ValidationError, labels.download_shipping_label, self.shipment.name)
		download.assert_not_called()

	def patch_labels(self, urls: list[str], content: bytes):
		client = MagicMock()
		client.get_label.return_value = urls
		patch.object(labels, "get_easypost_client", return_value=client).start()
		self.addCleanup(patch.stopall)
		return patch.object(labels.requests, "get", return_value=MagicMock(content=content))


def png_bytes(width: int, height: int) -> bytes:
	buffer = io.BytesIO()
	Image.new("RGB", (width, height), "white").save(buffer, "PNG")
	return buffer.getvalue()
