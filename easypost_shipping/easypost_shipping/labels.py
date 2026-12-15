# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Print-ready label PDFs.

EasyPost makes PNG labels in the Label Size for every carrier. A PDF from FedEx is always a letter
page with the label in a corner, so the app builds the PDF itself: one page per parcel, each page
exactly the Label Size.
"""

import io

import frappe
import requests
from frappe import _
from PIL import Image, UnidentifiedImageError
from requests.exceptions import RequestException

from easypost_shipping.easypost_shipping.easypost_client import DEFAULT_LABEL_SIZE, get_easypost_client
from easypost_shipping.easypost_shipping.shipping import get_booked_shipment

DOWNLOAD_TIMEOUT = (5, 30)  # connect, read


@frappe.whitelist(methods=["GET"])
def download_shipping_label(shipment: str):
	"""Show all parcel labels of a booked Shipment as one PDF in the browser."""
	shipment_doc = get_booked_shipment(shipment, "read")
	urls = get_easypost_client(shipment_doc.name).get_label(shipment_doc.shipment_id)
	if not urls:
		frappe.throw(_("EasyPost has no label for Shipment {0}.").format(shipment_doc.name))

	label_size = frappe.get_cached_doc("EasyPost Settings").label_size or DEFAULT_LABEL_SIZE
	frappe.local.response.update(
		{
			"type": "pdf",
			"filename": f"{shipment_doc.name}-labels.pdf",
			"filecontent": make_label_pdf([download_png(url) for url in urls], page_size(label_size)),
		}
	)


def make_label_pdf(images: list, page: tuple[float, float]) -> bytes:
	"""One page per label image. Every page is exactly `page` (width, height) in inches."""
	dpi = upright(images[0], page).width / page[0]
	size = (round(page[0] * dpi), round(page[1] * dpi))
	pages = [upright(image, page).resize(size) for image in images]

	buffer = io.BytesIO()
	pages[0].save(buffer, "PDF", save_all=True, append_images=pages[1:], resolution=dpi)
	return buffer.getvalue()


def upright(image, page: tuple[float, float]):
	"""Turn a landscape label onto a portrait page, and drop transparency, which PDF pages cannot hold."""
	image = image.convert("RGB")
	if (image.width > image.height) != (page[0] > page[1]):
		image = image.rotate(90, expand=True)
	return image


def page_size(label_size: str) -> tuple[float, float]:
	"""Label Size "4x6" is 4 by 6 inches."""
	width, height = (float(part) for part in label_size.lower().split("x"))
	return width, height


def download_png(url: str):
	if not url.startswith("https://"):
		frappe.throw(_("The label address from EasyPost is not secure."))
	try:
		response = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
		response.raise_for_status()
	except RequestException:
		frappe.throw(_("The label could not be downloaded from EasyPost. Try again."))

	try:
		image = Image.open(io.BytesIO(response.content))
	except UnidentifiedImageError:
		image = None
	if not image or image.format != "PNG":
		frappe.throw(_("The label is not a PNG image. Labels bought before the PNG change open as PDFs."))
	return image
