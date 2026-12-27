import React, { useEffect, useState } from "react";
import {
  addToCart,
  cancelOrder,
  clearCart,
  fetchCart,
  fetchMe,
  fetchMcpToken,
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
  updateProfile,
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
  const [mcpToken, setMcpToken] = useState("");
  const [authChecking, setAuthChecking] = useState(true);
  const [deliveryAddress, setDeliveryAddress] = useState(null);
  const [restaurants, setRestaurants] = useState([]);
  const [search, setSearch] = useState("");
  const [selectedRestaurant, setSelectedRestaurant] = useState(null);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState(EMPTY_CART);
  const [orders, setOrders] = useState([]);
  const [activeTab, setActiveTab] = useState("restaurants"); // "restaurants" | "orders"
  const [showCart, setShowCart] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [darkMode, setDarkMode] = useState(
    () => window.localStorage.getItem("twiggy_dark_mode") === "true"
  );
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    document.body.classList.toggle("dark-mode", darkMode);
    window.localStorage.setItem("twiggy_dark_mode", String(darkMode));
  }, [darkMode]);

  useEffect(() => {
    async function restoreSession() {
      try {
        if (getSavedToken()) {
          const restoredUser = await loadUserData();
          if (restoredUser) {
            const tokenData = await fetchMcpToken();
            setMcpToken(tokenData.token);
            await restoreDeliveryAddress(restoredUser);
          }
        }
      } catch (err) {
        setError(err.message);
      }
      setAuthChecking(false);
    }

    restoreSession();
  }, []);

  async function loadRestaurants(query, address = deliveryAddress) {
    try {
      const data = await fetchRestaurants(query, address);
      setRestaurants(data);
      return data;
    } catch (err) {
      setError(err.message);
      return null;
    }
  }

  async function loadUserData() {
    try {
      const me = await fetchMe();
      setUser(me);
      const [cartData, ordersData] = await Promise.all([fetchCart(), fetchOrders()]);
      setCart(cartData);
      setOrders(ordersData);
      return me;
    } catch {
      saveToken("");
      setUser(null);
      setCart(EMPTY_CART);
      setOrders([]);
      return null;
    }
  }

  async function restoreDeliveryAddress(profile) {
    const key = `twiggy_delivery_address_${profile.id}`;
    let savedAddress = profile.address && profile.city && profile.pincode
      ? {
          address_line: profile.address,
          city: profile.city,
          pincode: profile.pincode,
          country: "India",
        }
      : null;
    try {
      savedAddress =
        savedAddress || JSON.parse(sessionStorage.getItem(key) || "null");
    } catch {
      sessionStorage.removeItem(key);
      return;
    }
    if (!savedAddress) {
      setDeliveryAddress(null);
      setRestaurants(await fetchRestaurants("").catch(() => []));
      return;
    }

    const restaurantsForAddress = await fetchRestaurants("", savedAddress).catch(
      () => null
    );
    if (!restaurantsForAddress) {
      sessionStorage.removeItem(key);
      setDeliveryAddress(null);
      setRestaurants(await fetchRestaurants("").catch(() => []));
      return;
    }
    setDeliveryAddress(savedAddress);
    setRestaurants(restaurantsForAddress);
  }

  function handleChangeAddress() {
    sessionStorage.removeItem(`twiggy_delivery_address_${user.id}`);
    setDeliveryAddress(null);
    loadRestaurants("", null);
    setSelectedRestaurant(null);
    setMenu([]);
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
    setMcpToken(authData.mcp_token);
    setDeliveryAddress(null);
    setUser(authData.user);
    flash(`Welcome, ${authData.user.name}!`);
    const authenticatedUser = await loadUserData();
    if (authenticatedUser) {
      await restoreDeliveryAddress(authenticatedUser);
    }
  }

  async function handleLogout() {
    try {
      await logoutUser();
    } catch {
      // ignore network error on logout
    }
    saveToken("");
    setMcpToken("");
    setUser(null);
    setDeliveryAddress(null);
    setRestaurants([]);
    setSelectedRestaurant(null);
    setMenu([]);
    setCart(EMPTY_CART);
    setOrders([]);
    setActiveTab("restaurants");
    flash("Logged out.");
  }

  async function handleAddToCart(dishId) {
    if (!user) {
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
    const preview = await previewOrder(address);
    const savedAddress = preview.address;
    const updatedUser = await updateProfile({
      address: savedAddress.address_line,
      city: savedAddress.city,
      pincode: savedAddress.pincode,
    });
    setUser(updatedUser);
    setDeliveryAddress(savedAddress);
    sessionStorage.setItem(
      `twiggy_delivery_address_${updatedUser.id}`,
      JSON.stringify(savedAddress)
    );
    return preview;
  }

  async function handleProfileUpdate(payload) {
    const updatedUser = await updateProfile(payload);
    setUser(updatedUser);
    flash("Profile preferences saved.");
    return updatedUser;
  }

  async function handlePlaceOrder(address, previewToken, highValueConfirmed) {
    const newOrder = await placeOrder(address, previewToken, highValueConfirmed);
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
    loadRestaurants(search, deliveryAddress);
  }

  const dishNameCounts = new Map();
  for (const dish of menu) {
    dishNameCounts.set(dish.name, (dishNameCounts.get(dish.name) || 0) + 1);
  }
  const dishNameOccurrences = new Map();
  const menuItems = menu.map((dish) => {
    const occurrence = (dishNameOccurrences.get(dish.name) || 0) + 1;
    dishNameOccurrences.set(dish.name, occurrence);
    return {
      ...dish,
      menuOption: dishNameCounts.get(dish.name) > 1 ? occurrence : null,
    };
  });

  if (authChecking) {
    return (
      <div className="auth-screen">
        <div className="brand">Twiggy Genie</div>
        <p className="muted">Checking your session...</p>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="auth-screen auth-entry-screen">
        <div className="auth-brand">
          <span className="auth-brand-mark" aria-hidden="true">t</span>
          <span className="brand">twiggy genie</span>
        </div>
        <main className="auth-content auth-entry-content">
          <section className="auth-intro">
            <span className="auth-kicker">GOOD FOOD, JUST A FEW CLICKS AWAY</span>
            <h1>Welcome to<br />Twiggy Genie.</h1>
            <p>Sign in to discover your next favourite meal, delivered from restaurants near you.</p>
            <div className="auth-promise">
              <span aria-hidden="true">✓</span>
              <span>Sign in now. Add your delivery address at checkout.</span>
            </div>
          </section>
          <AuthModal onSuccess={handleAuthSuccess} required />
        </main>
        <div className="auth-footer">Made for your next delicious moment.</div>
      </div>
    );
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
          {deliveryAddress ? (
            <>
              <span className="muted small">Delivering to {deliveryAddress.city}</span>
              <button className="btn-nav" onClick={handleChangeAddress}>
                Change address
              </button>
            </>
          ) : (
            <span className="muted small">Delivery destination entered at checkout</span>
          )}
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
        </nav>
      </header>

      <main className="container">
        {notice && <div className="banner success">{notice}</div>}
        {error && <div className="banner error">{error}</div>}

        <div className="chat-page" hidden={activeTab !== "chat"}>
          <ChatPanel
            mcpToken={mcpToken}
            cart={cart}
            deliveryAddress={deliveryAddress}
            selectedRestaurantId={selectedRestaurant?.restaurant_id || null}
            onChangeAddress={handleChangeAddress}
            onUpdateQty={handleUpdateQty}
            onRemove={handleRemoveFromCart}
            onClearCart={handleClearCart}
            onRefreshCart={loadUserData}
            onOrderChanged={loadUserData}
          />
        </div>

        {activeTab === "orders" ? (
          <OrdersPanel
            orders={orders}
            onCancel={handleCancelOrder}
            onRefresh={loadUserData}
          />
        ) : activeTab === "restaurants" ? (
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
                  {menuItems.map((dish) => (
                    <div className="list-card" key={dish.dish_id}>
                      <div className="row">
                        <div>
                          <strong>{dish.name}</strong>
                          {dish.menuOption && (
                            <span className="muted small">
                              {" "}• Menu option {dish.menuOption}
                            </span>
                          )}
                          <div className="muted small">
                            {dish.veg_type} • {dish.prep_minutes} min prep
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
        ) : null}
      </main>

      {showCart && user && (
        <CartDrawer
          cart={cart}
          deliveryAddress={deliveryAddress}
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
          darkMode={darkMode}
          onToggleDarkMode={() => setDarkMode((enabled) => !enabled)}
          onSaveProfile={handleProfileUpdate}
          onClose={() => setShowSettings(false)}
        />
      )}
    </div>
  );
}
