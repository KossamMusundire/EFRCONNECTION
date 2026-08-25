app_name = "verifone_pos"
app_title = "Verifone POS"
app_publisher = "EFR Connection"
app_description = "Card payments for ERPNext POS via on-site Verifone / eSocket.POS gateway"
app_email = "support@example.com"
app_license = "mit"
required_apps = ["erpnext"]

doctype_js = {
    "POS Invoice": "public/js/pos_invoice.js"
}

page_js = {
    "point-of-sale": "public/js/point_of_sale.js"
}
