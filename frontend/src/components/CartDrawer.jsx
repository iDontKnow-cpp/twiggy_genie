import React, { useState } from "react";

export default function CartDrawer({
  cart,
  defaultAddress,
  onClose,
  onUpdateQty,
  onRemove,
  onClear,
  onPlaceOrder,
}) {
  const [address, setAddress] = useState(defaultAddress || "");
  const [placing, setPlacing] = useState(false);

  async function handleCheckout() {
    setPlacing(true);
    try {
      await onPlaceOrder(address);
    } finally {
      setPlacing(false);
    }
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Your Cart ({cart.total_items})</h2>
          <button className="btn-text" onClick={onClose}>
            ✕
          </button>
        </div>

        {cart.items.length === 0 ? (
          <p className="muted">Your cart is empty. Add dishes from a restaurant menu.</p>
        ) : (
          <>
            <div className="cart-list">
              {cart.items.map((item) => (
                <div className="cart-item" key={item.dish_id}>
                  <div>
                    <strong>{item.dish_name}</strong>
                    <div className="muted">₹{item.unit_price.toFixed(2)} each</div>
                  </div>
                  <div className="qty-controls">
                    <button
                      className="btn-small"
                      onClick={() =>
                        item.quantity > 1
                          ? onUpdateQty(item.dish_id, item.quantity - 1)
                          : onRemove(item.dish_id)
                      }
                    >
                      −
                    </button>
                    <span>{item.quantity}</span>
                    <button
                      className="btn-small"
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                    >
                      +
                    </button>
                    <button
                      className="btn-text danger"
                      onClick={() => onRemove(item.dish_id)}
                    >
                      Remove
                    </button>
                  </div>
                  <div className="line-total">₹{item.line_total.toFixed(2)}</div>
                </div>
              ))}
            </div>

            <div className="cart-summary">
              <div className="row">
                <span>Subtotal</span>
                <span>₹{cart.subtotal.toFixed(2)}</span>
              </div>
              <div className="row">
                <span>Delivery Fee</span>
                <span>₹{cart.delivery_fee.toFixed(2)}</span>
              </div>
              <div className="row total">
                <span>Total (server-calculated)</span>
                <span>₹{cart.total_amount.toFixed(2)}</span>
              </div>
            </div>

            <label className="address-box">
              Delivery Address
              <input
                type="text"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="Enter delivery address"
              />
            </label>

            <div className="drawer-actions">
              <button className="btn-secondary" onClick={onClear}>
                Clear Cart
              </button>
              <button
                className="btn-primary"
                onClick={handleCheckout}
                disabled={placing}
              >
                {placing ? "Placing..." : "Place Order"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
