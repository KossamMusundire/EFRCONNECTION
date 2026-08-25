frappe.ui.form.on("POS Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 0 || frm.is_new()) {
			return;
		}
		frm.add_custom_button(__("Card"), () => startVerifonePayment(frm), __("Pay"));
	},
});

function startVerifonePayment(frm) {
	frappe.dom.freeze(__("Please complete payment on terminal"));
	frappe.call({
		method: "verifone_pos.api.start_card_payment",
		args: { pos_invoice: frm.doc.name, amount: frm.doc.grand_total },
	})
		.then((r) => pollUntilDone(frm, r.message))
		.catch(() => frappe.dom.unfreeze());
}

function pollUntilDone(frm, payment) {
	const started = Date.now();
	const timeoutMs = 130000;

	function tick() {
		return frappe
			.call({
				method: "verifone_pos.api.poll_card_payment",
				args: { payment_id: payment.payment_id, apply_on_approve: 1 },
			})
			.then((r) => {
				const result = r.message || {};
				if (result.status === "PROCESSING" || result.status === "CREATED") {
					if (Date.now() - started > timeoutMs) {
						frappe.dom.unfreeze();
						frappe.msgprint({
							title: __("Card payment"),
							indicator: "orange",
							message: result.cashier_message,
						});
						return;
					}
					return new Promise((resolve) => setTimeout(resolve, 2000)).then(tick);
				}
				frappe.dom.unfreeze();
				frm.reload_doc();
				if (result.status === "APPROVED") {
					frappe.show_alert({ message: result.cashier_message, indicator: "green" });
					return frappe.call({
						method: "verifone_pos.api.submit_paid_invoice",
						args: { pos_invoice: frm.doc.name, payment_id: result.payment_id },
					}).then(() => frm.reload_doc());
				}
				frappe.msgprint({
					title: __("Card payment"),
					indicator: result.status === "UNKNOWN" ? "orange" : "red",
					message: result.cashier_message,
				});
			});
	}

	return tick();
}
