import React from "react";

export default function OrdersPanel({ orders, onCancel, onRefresh }) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Order History</h2>
        <button className="btn-secondary" onClick={onRefresh}>
          Refresh
        </button>
      </div>

      {orders.length === 0 ? (
        <p className="muted">You have not placed any orders yet.</p>
      ) : (
        <div className="orders-list">
          {orders.map((order) => (
            <div className="order-card" key={order.order_id}>
              <div className="row">
                <strong>{order.order_id}</strong>
                <span className={`badge status-${order.status.toLowerCase().replaceAll(" ", "-")}`}>
                  {order.status}
                </span>
              </div>

              <div className="muted small">
                Restaurant: {order.restaurant_id} •{" "}
                {new Date(order.created_at).toLocaleString()}
              </div>

              <ul className="order-items">
                {order.items.map((item) => (
                  <li key={item.dish_id}>
                    {item.quantity} × {item.dish_name} — ₹{item.line_total.toFixed(2)}
                  </li>
                ))}
              </ul>

              <div className="row">
                <strong>Total: ₹{order.total_amount.toFixed(2)}</strong>
                {order.status === "Placed" && (
                  <button
                    className="btn-danger"
                    onClick={() => onCancel(order.order_id)}
                  >
                    Cancel Order
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
