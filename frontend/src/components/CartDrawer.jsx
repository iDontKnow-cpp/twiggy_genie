import React, { useEffect, useRef, useState } from "react";

export default function CartDrawer({
  cart,
  deliveryAddress,
  onClose,
  onUpdateQty,
  onRemove,
  onClear,
  onPreviewOrder,
  onPlaceOrder,
}) {
  const [addressLine, setAddressLine] = useState(deliveryAddress?.address_line || "");
  const [city, setCity] = useState(deliveryAddress?.city || "");
  const [pincode, setPincode] = useState(deliveryAddress?.pincode || "");
  const [preview, setPreview] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [checkoutError, setCheckoutError] = useState("");
  const busy = useRef(false);
  const cartSignature = cart.items
    .map((item) => `${item.dish_id}:${item.quantity}`)
    .join("|");

  useEffect(() => {
    setPreview(null);
  }, [cartSignature]);

  useEffect(() => {
    setAddressLine(deliveryAddress?.address_line || "");
    setCity(deliveryAddress?.city || "");
    setPincode(deliveryAddress?.pincode || "");
    setPreview(null);
  }, [deliveryAddress]);

  function buildDeliveryAddress() {
    return {
      address_line: addressLine.trim(),
      city: city.trim(),
      pincode: pincode.trim(),
      country: "India",
    };
  }

  async function handleReview() {
    if (busy.current || cart.items.length === 0) return;
    busy.current = true;
    setPreviewing(true);
    setCheckoutError("");
    try {
      const result = await onPreviewOrder(buildDeliveryAddress());
      setPreview(result);
    } catch (err) {
      setPreview(null);
      setCheckoutError(err.message);
    } finally {
      busy.current = false;
      setPreviewing(false);
    }
  }

  async function handleCheckout() {
    if (busy.current || !preview || cart.items.length === 0) return;
    const highValueConfirmed = Number(preview.total_amount) > 2000;
    if (
      highValueConfirmed &&
      !window.confirm(
        `This order total is ₹${Number(preview.total_amount).toFixed(2)}, above ₹2,000. Confirm that you want to continue.`
      )
    ) {
      return;
    }
    busy.current = true;
    setPlacing(true);
    setCheckoutError("");
    try {
      await onPlaceOrder(
        buildDeliveryAddress(),
        preview.preview_token,
        highValueConfirmed
      );
    } catch (err) {
      setCheckoutError(err.message);
      setPreview(null);
    } finally {
      busy.current = false;
      setPlacing(false);
    }
  }

  function updateAddress(setter) {
    return (event) => {
      setter(event.target.value);
      setPreview(null);
      setCheckoutError("");
    };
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
                      disabled={previewing || placing}
                    >
                      −
                    </button>
                    <span>{item.quantity}</span>
                    <button
                      className="btn-small"
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                      disabled={previewing || placing}
                    >
                      +
                    </button>
                    <button
                      className="btn-text danger"
                      onClick={() => onRemove(item.dish_id)}
                      disabled={previewing || placing}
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
              Address line
              <input
                type="text"
                value={addressLine}
                onChange={updateAddress(setAddressLine)}
                placeholder="Flat / building, street"
                maxLength={500}
                required
                disabled={previewing || placing}
              />
            </label>

            <div className="checkout-address-grid">
              <label className="address-box">
                City
                <input
                  type="text"
                  value={city}
                  onChange={updateAddress(setCity)}
                  placeholder="Choose a serviceable city"
                  list="serviceable-cities"
                  required
                  disabled={previewing || placing}
                />
                <datalist id="serviceable-cities">
                  <option value="Bengaluru" />
                  <option value="Mumbai" />
                  <option value="Delhi" />
                  <option value="Hyderabad" />
                  <option value="Chennai" />
                  <option value="Pune" />
                </datalist>
              </label>
              <label className="address-box">
                PIN code
                <input
                  type="text"
                  value={pincode}
                  onChange={(event) => {
                    setPincode(event.target.value.replace(/\D/g, "").slice(0, 6));
                    setPreview(null);
                    setCheckoutError("");
                  }}
                  placeholder="6 digits"
                  inputMode="numeric"
                  pattern="[1-9][0-9]{5}"
                  maxLength={6}
                  required
                  disabled={previewing || placing}
                />
              </label>
              <label className="address-box">
                Country
                <input type="text" value="India" readOnly />
              </label>
            </div>

            {preview && (
              <div className="info-box" aria-live="polite">
                <div>
                  <strong>Delivery ETA:</strong> {preview.estimated_delivery_time}
                  {" · "}
                  {preview.distance_km} km estimated route distance
                </div>
                <div>
                  <strong>Reviewed total:</strong> ₹{preview.total_amount.toFixed(2)}
                  {" (including ₹"}
                  {preview.delivery_fee.toFixed(2)} delivery)
                </div>
              </div>
            )}
            {checkoutError && <p className="error" role="alert">{checkoutError}</p>}

            <div className="drawer-actions">
              <button
                className="btn-secondary"
                onClick={onClear}
                disabled={previewing || placing}
              >
                Clear Cart
              </button>
              {!preview ? (
                <button
                  className="btn-primary"
                  onClick={handleReview}
                  disabled={previewing || placing}
                >
                  {previewing ? "Checking delivery..." : "Review Order"}
                </button>
              ) : (
                <>
                  <button
                    className="btn-secondary"
                    onClick={() => setPreview(null)}
                    disabled={placing}
                  >
                    Edit details
                  </button>
                  <button
                    className="btn-primary"
                    onClick={handleCheckout}
                    disabled={placing || previewing}
                  >
                    {placing ? "Placing..." : "Confirm & Place Order"}
                  </button>
                </>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
