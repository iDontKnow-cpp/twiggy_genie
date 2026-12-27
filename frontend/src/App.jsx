import React, { useEffect, useState } from "react";
import {
  addToCart,
  cancelOrder,
  clearCart,
  fetchCart,
  fetchMe,
  fetchMenu,
  fetchOrders,
  fetchRestaurants,
  getSavedToken,
  logoutUser,
  placeOrder,
  previewOrder,
  removeFromCart,
  saveToken,
  updateCartItem,
} from "./api.js";
import AuthModal from "./components/AuthModal.jsx";
import CartDrawer from "./components/CartDrawer.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import OrdersPanel from "./components/OrdersPanel.jsx";
import SettingsModal from "./components/SettingsModal.jsx";

const EMPTY_CART = {
  items: [],
  restaurant_id: null,
  total_items: 0,
  subtotal: 0,
  delivery_fee: 0,
  total_amount: 0,
};

export default function App() {
  const [user, setUser] = useState(null);
  const [restaurants, setRestaurants] = useState([]);
  const [search, setSearch] = useState("");
  const [selectedRestaurant, setSelectedRestaurant] = useState(null);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState(EMPTY_CART);
  const [orders, setOrders] = useState([]);
  const [activeTab, setActiveTab] = useState("restaurants"); // "restaurants" | "orders"
  const [showAuth, setShowAuth] = useState(false);
  const [showCart, setShowCart] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    loadRestaurants("");
    if (getSavedToken()) {
      loadUserData();
    }
  }, []);

  async function loadRestaurants(query) {
    try {
      const data = await fetchRestaurants(query);
      setRestaurants(data);
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadUserData() {
    try {
      const me = await fetchMe();
      setUser(me);
      const [cartData, ordersData] = await Promise.all([fetchCart(), fetchOrders()]);
      setCart(cartData);
      setOrders(ordersData);
    } catch {
      saveToken("");
      setUser(null);
      setCart(EMPTY_CART);
      setOrders([]);
    }
  }

  async function handleSelectRestaurant(restaurant) {
    setSelectedRestaurant(restaurant);
    setError("");
    try {
      const dishes = await fetchMenu(restaurant.restaurant_id);
      setMenu(dishes);
    } catch (err) {
      setError(err.message);
    }
  }

  function flash(msg) {
    setNotice(msg);
    setError("");
    setTimeout(() => setNotice(""), 3000);
  }

  async function handleAuthSuccess(authData) {
    saveToken(authData.access_token);
    setUser(authData.user);
    setShowAuth(false);
    flash(`Welcome, ${authData.user.name}!`);
    await loadUserData();
  }

  async function handleLogout() {
    try {
      await logoutUser();
    } catch {
      // ignore network error on logout
    }
    saveToken("");
    setUser(null);
    setCart(EMPTY_CART);
    setOrders([]);
    setActiveTab("restaurants");
    flash("Logged out.");
  }

  async function handleAddToCart(dishId) {
    if (!user) {
      setShowAuth(true);
      return;
    }
    try {
      const updated = await addToCart(dishId, 1);
      setCart(updated);
      flash("Added to cart.");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleUpdateQty(dishId, qty) {
    try {
      const updated = await updateCartItem(dishId, qty);
      setCart(updated);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRemoveFromCart(dishId) {
    try {
      const updated = await removeFromCart(dishId);
      setCart(updated);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleClearCart() {
    try {
      const updated = await clearCart();
      setCart(updated);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePreviewOrder(address) {
    return previewOrder(address);
  }

  async function handlePlaceOrder(address, previewToken) {
    const newOrder = await placeOrder(address, previewToken);
    setCart(EMPTY_CART);
    setShowCart(false);
    setOrders((prev) => [newOrder, ...prev]);
    setActiveTab("orders");
    flash(`Order ${newOrder.order_id} placed!`);
    return newOrder;
  }

  async function handleCancelOrder(orderId) {
    try {
      const updated = await cancelOrder(orderId);
      setOrders((prev) => prev.map((o) => (o.order_id === orderId ? updated : o)));
      flash(`Order ${orderId} cancelled.`);
    } catch (err) {
      setError(err.message);
    }
  }

  function handleSearchSubmit(e) {
    e.preventDefault();
    loadRestaurants(search);
  }

  return (
    <div className="app">
      <header className="navbar">
        <div className="brand" onClick={() => setActiveTab("restaurants")}>
          Twiggy Genie
        </div>
        <nav className="nav-actions">
          <button
            className={activeTab === "restaurants" ? "btn-nav active" : "btn-nav"}
            onClick={() => setActiveTab("restaurants")}
          >
            Restaurants
          </button>
          {user && (
            <>
              <button
                className={activeTab === "chat" ? "btn-nav active" : "btn-nav"}
                onClick={() => setActiveTab("chat")}
              >
                Genie Chat
              </button>
              <button
                className={activeTab === "orders" ? "btn-nav active" : "btn-nav"}
                onClick={() => setActiveTab("orders")}
              >
                Orders ({orders.length})
              </button>
              <button className="btn-nav" onClick={() => setShowCart(true)}>
                Cart ({cart.total_items})
              </button>
              <button className="btn-nav" onClick={() => setShowSettings(true)}>
                Settings
              </button>
              <button className="btn-secondary" onClick={handleLogout}>
                Logout
              </button>
            </>
          )}
          {!user && (
            <button className="btn-primary" onClick={() => setShowAuth(true)}>
              Login / Register
            </button>
          )}
        </nav>
      </header>

      <main className="container">
        {notice && <div className="banner success">{notice}</div>}
        {error && <div className="banner error">{error}</div>}

        {activeTab === "chat" && user ? (
          <ChatPanel
            cart={cart}
            onUpdateQty={handleUpdateQty}
            onRemove={handleRemoveFromCart}
            onClearCart={handleClearCart}
            onRefreshCart={loadUserData}
            onOrderChanged={loadUserData}
          />
        ) : activeTab === "orders" && user ? (
          <OrdersPanel
            orders={orders}
            onCancel={handleCancelOrder}
            onRefresh={loadUserData}
          />
        ) : (
          <div className="grid">
            <section className="panel">
              <h2>Restaurants</h2>
              <form className="search-bar" onSubmit={handleSearchSubmit}>
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search by name or cuisine..."
                />
                <button type="submit" className="btn-primary">
                  Search
                </button>
              </form>

              <div className="list">
                {restaurants.length === 0 ? (
                  <p className="muted">No restaurants found.</p>
                ) : (
                  restaurants.map((r) => (
                    <div
                      key={r.restaurant_id}
                      className={
                        selectedRestaurant?.restaurant_id === r.restaurant_id
                          ? "list-card selected"
                          : "list-card"
                      }
                      onClick={() => handleSelectRestaurant(r)}
                    >
                      <div className="row">
                        <strong>{r.name}</strong>
                        <span>⭐ {r.rating ?? "N/A"}</span>
                      </div>
                      <div className="muted small">
                        {r.cuisine} • {r.is_open ? "Open" : "Closed"}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </section>

            <section className="panel">
              <h2>
                {selectedRestaurant ? `${selectedRestaurant.name} Menu` : "Select a Restaurant"}
              </h2>
              {!selectedRestaurant ? (
                <p className="muted">Click a restaurant on the left to view its menu.</p>
              ) : menu.length === 0 ? (
                <p className="muted">No dishes available.</p>
              ) : (
                <div className="list">
                  {menu.map((dish) => (
                    <div className="list-card" key={dish.dish_id}>
                      <div className="row">
                        <div>
                          <strong>{dish.name}</strong>
                          <div className="muted small">
                            {dish.veg_type}
                            {dish.jain_friendly ? " • Jain friendly" : ""}
                          </div>
                        </div>
                        <div className="dish-actions">
                          <strong>₹{Number(dish.price).toFixed(2)}</strong>
                          <button
                            className="btn-primary btn-small"
                            disabled={!dish.is_available}
                            onClick={() => handleAddToCart(dish.dish_id)}
                          >
                            {dish.is_available ? "Add" : "Unavailable"}
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </main>

      {showAuth && (
        <AuthModal onSuccess={handleAuthSuccess} onClose={() => setShowAuth(false)} />
      )}

      {showCart && user && (
        <CartDrawer
          cart={cart}
          onClose={() => setShowCart(false)}
          onUpdateQty={handleUpdateQty}
          onRemove={handleRemoveFromCart}
          onClear={handleClearCart}
          onPreviewOrder={handlePreviewOrder}
          onPlaceOrder={handlePlaceOrder}
        />
      )}

      {showSettings && user && (
        <SettingsModal
          user={user}
          onUserUpdated={loadUserData}
          onClose={() => setShowSettings(false)}
        />
      )}
    </div>
  );
}
