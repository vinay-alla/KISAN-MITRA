// @ts-check
// Paying the advance on an order with Razorpay Checkout. The amount comes from the server (never from this page), and nothing counts
// as paid until the server has checked Razorpay's signature on the answer, so closing the window or lying here changes nothing.
import { api, ApiError } from './api.js';

const CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js';

/** @type {Promise<any> | null} */
let loading = null;

/** Loads Razorpay's checkout script once. Rejects when the phone cannot reach it. */
export function loadCheckout() {
  const existing = /** @type {any} */ (globalThis).Razorpay;
  if (existing) return Promise.resolve(existing);
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const el = document.createElement('script');
      el.src = CHECKOUT_SRC;
      el.async = true;
      el.onload = () => (/** @type {any} */ (globalThis).Razorpay ? resolve(/** @type {any} */ (globalThis).Razorpay) : reject(new Error('checkout missing')));
      el.onerror = () => { loading = null; reject(new Error('checkout blocked')); };
      document.head.appendChild(el);
    });
  }
  return loading;
}

/**
 * The advance still to be paid on this order, or null when nothing is due (no advance asked, already paid).
 * @param {{advance?: {amount: number, status: string} | null}} order
 */
export function advanceDue(order) {
  return order?.advance && order.advance.status === 'due' ? order.advance : null;
}

/**
 * Starts a payment on the server, opens Razorpay Checkout, and sends its answer back to be checked.
 * Resolves 'paid' (the server confirmed it), 'closed' (the buyer closed the window), or rejects with an ApiError / Error.
 * @param {string} orderId
 * @param {{loader?: () => Promise<any>}} [deps] replaced in tests
 * @returns {Promise<'paid' | 'closed'>}
 */
export async function payAdvance(orderId, { loader = loadCheckout } = {}) {
  const started = await api.post(`api/orders/${encodeURIComponent(orderId)}/payments`, {});
  const Razorpay = await loader();
  const c = started.checkout;
  return new Promise((resolve, reject) => {
    const checkout = new Razorpay({
      key: c.keyId,
      order_id: c.orderId,
      amount: c.amount,
      currency: c.currency,
      name: 'Kisan Mitra',
      description: `Advance for order ${orderId}`,
      handler: async (/** @type {{razorpay_order_id: string, razorpay_payment_id: string, razorpay_signature: string}} */ answer) => {
        try {
          await api.post(`api/orders/${encodeURIComponent(orderId)}/payments/verify`, {
            razorpayOrderId: answer.razorpay_order_id, razorpayPaymentId: answer.razorpay_payment_id, razorpaySignature: answer.razorpay_signature,
          });
          resolve('paid');
        } catch (err) { reject(err); }
      },
      modal: { ondismiss: () => resolve('closed') },
    });
    if (typeof checkout.on === 'function') checkout.on('payment.failed', () => { /* the buyer can try again from the same window */ });
    checkout.open();
  });
}

export { ApiError };
