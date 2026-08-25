/**
 * Standard ERPNext Point of Sale page.
 * When the configured Card mode of payment is used, wait for Verifone
 * instead of letting the cashier confirm a card payment by hand.
 */
frappe.provide("verifone_pos");

verifone_pos.patchPointOfSale = function patchPointOfSale() {
	if (!window.erpnext || !erpnext.PointOfSale || !erpnext.PointOfSale.Payment) {
		return;
	}
	if (erpnext.PointOfSale.Payment.prototype.__verifonePatched) {
		return;
	}
	erpnext.PointOfSale.Payment.prototype.__verifonePatched = true;

	const original =
		erpnext.PointOfSale.Payment.prototype.submit_invoice ||
		erpnext.PointOfSale.Payment.prototype.finalize_payment;

	if (!original) {
		return;
	}

	const methodName = erpnext.PointOfSale.Payment.prototype.submit_invoice
		? "submit_invoice"
		: "finalize_payment";

	erpnext.PointOfSale.Payment.prototype[methodName] = async function verifoneSubmit() {
		const invoiceDoc = this.events && this.events.get_frm
			? this.events.get_frm().doc
			: this.frm && this.frm.doc;
		if (!invoiceDoc || !invoiceDoc.name) {
			return original.apply(this, arguments);
		}

		const cardRow = (invoiceDoc.payments || []).find((row) => row.type === "Bank" || row.type === "Card");
		if (!cardRow || !cardRow.amount) {
			return original.apply(this, arguments);
		}

		frappe.dom.freeze(__("Please complete payment on terminal"));
		try {
			const started = await frappe.call({
				method: "verifone_pos.api.start_card_payment",
				args: { pos_invoice: invoiceDoc.name, amount: invoiceDoc.grand_total },
			});
			const payment = started.message;
			const deadline = Date.now() + 130000;
			let result = payment;
			while (result.status === "PROCESSING" || result.status === "CREATED") {
				if (Date.now() > deadline) {
					break;
				}
				await new Promise((resolve) => setTimeout(resolve, 2000));
				const polled = await frappe.call({
					method: "verifone_pos.api.poll_card_payment",
					args: { payment_id: payment.payment_id, apply_on_approve: 1 },
				});
				result = polled.message;
			}
			frappe.dom.unfreeze();
			if (result.status !== "APPROVED") {
				frappe.msgprint({
					title: __("Card payment"),
					indicator: result.status === "UNKNOWN" ? "orange" : "red",
					message: result.cashier_message,
				});
				return;
			}
			return original.apply(this, arguments);
		} catch (error) {
			frappe.dom.unfreeze();
			throw error;
		}
	};
};

$(document).on("page-change", () => {
	setTimeout(verifone_pos.patchPointOfSale, 800);
});
frappe.ready(() => setTimeout(verifone_pos.patchPointOfSale, 800));
