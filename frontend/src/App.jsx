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

const SERVICEABLE_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
];

export default function App() {
  const [user, setUser] = useState(null);
  const [mcpToken, setMcpToken] = useState("");
  const [authChecking, setAuthChecking] = useState(true);
  const [deliveryAddress, setDeliveryAddress] = useState(null);
  const [addressLineInput, setAddressLineInput] = useState("");
  const [cityInput, setCityInput] = useState("");
  const [pincodeInput, setPincodeInput] = useState("");
  const [savingAddress, setSavingAddress] = useState(false);
  const [serviceableCities, setServiceableCities] = useState(SERVICEABLE_CITIES);
  const [unsupportedCity, setUnsupportedCity] = useState(false);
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
            await restoreDeliveryAddress(restoredUser.id);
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
    if (!address) return [];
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

  async function restoreDeliveryAddress(userId) {
    const key = `twiggy_delivery_address_${userId}`;
    let savedAddress;
    try {
      savedAddress = JSON.parse(sessionStorage.getItem(key) || "null");
    } catch {
      sessionStorage.removeItem(key);
      return;
    }
    if (!savedAddress) return;

    const restaurantsForAddress = await fetchRestaurants("", savedAddress).catch(
      () => null
    );
    if (!restaurantsForAddress) {
      sessionStorage.removeItem(key);
      return;
    }
    setAddressLineInput(savedAddress.address_line);
    setCityInput(savedAddress.city);
    setPincodeInput(savedAddress.pincode);
    setDeliveryAddress(savedAddress);
    setRestaurants(restaurantsForAddress);
  }

  async function handleAddressSubmit(event) {
    event.preventDefault();
    if (savingAddress) return;

    const address = {
      address_line: addressLineInput.trim(),
      city: cityInput.trim(),
      pincode: pincodeInput.trim(),
      country: "India",
    };
    setSavingAddress(true);
    setError("");
    try {
      const restaurantsForAddress = await fetchRestaurants("", address);
      setRestaurants(restaurantsForAddress);
      setDeliveryAddress(address);
      setUnsupportedCity(false);
      sessionStorage.setItem(
        `twiggy_delivery_address_${user.id}`,
        JSON.stringify(address)
      );
      setSelectedRestaurant(null);
      setMenu([]);
    } catch (err) {
      if (err.code === "UNSUPPORTED_CITY") {
        setServiceableCities(err.serviceableCities);
        setUnsupportedCity(true);
      } else {
        setUnsupportedCity(false);
      }
      setError(err.message);
    } finally {
      setSavingAddress(false);
    }
  }

  function chooseServiceableCity(city) {
    setCityInput(city);
    setAddressLineInput("");
    setPincodeInput("");
    setUnsupportedCity(false);
    setError("");
  }

  function handleChangeAddress() {
    sessionStorage.removeItem(`twiggy_delivery_address_${user.id}`);
    setDeliveryAddress(null);
    setRestaurants([]);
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
      await restoreDeliveryAddress(authenticatedUser.id);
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
              <span>First, sign in. Then choose where to deliver.</span>
            </div>
          </section>
          <AuthModal onSuccess={handleAuthSuccess} required />
        </main>
        <div className="auth-footer">Made for your next delicious moment.</div>
      </div>
    );
  }

  if (!deliveryAddress) {
    return (
      <div className="auth-screen">
        <div className="brand">Twiggy Genie</div>
        <main className="auth-content">
          <h1>Where should we deliver?</h1>
          <p className="muted">
            Enter the destination address to see restaurants that deliver there.
            Ordering for a friend? Enter their delivery address.
          </p>
          {error && <div className="banner error">{error}</div>}
          <section className="panel service-area-panel">
            <strong>
              {unsupportedCity
                ? "We don't deliver to that city yet. Choose a delivery city:"
                : "Currently available delivery cities"}
            </strong>
            <p className="muted small">
              Select a city to fill it in, then enter the full recipient address and matching PIN code.
            </p>
            <div className="city-options">
              {serviceableCities.map((city) => (
                <button
                  className={cityInput === city ? "city-option selected" : "city-option"}
                  key={city}
                  onClick={() => chooseServiceableCity(city)}
                  type="button"
                >
                  {city}
                </button>
              ))}
            </div>
          </section>
          <form className="panel form address-form" onSubmit={handleAddressSubmit}>
            <label>
              Address
              <input
                value={addressLineInput}
                onChange={(event) => setAddressLineInput(event.target.value)}
                maxLength={500}
                autoComplete="street-address"
                required
              />
            </label>
            <label>
              City
              <input
                value={cityInput}
                onChange={(event) => setCityInput(event.target.value)}
                list="serviceable-cities"
                autoComplete="address-level2"
                required
              />
              <datalist id="serviceable-cities">
                {serviceableCities.map((city) => <option key={city} value={city} />)}
              </datalist>
            </label>
            <label>
              PIN code
              <input
                value={pincodeInput}
                onChange={(event) =>
                  setPincodeInput(event.target.value.replace(/\D/g, "").slice(0, 6))
                }
                inputMode="numeric"
                autoComplete="postal-code"
                pattern="[1-9][0-9]{5}"
                title="Enter a valid 6-digit Indian PIN code"
                required
              />
            </label>
            <label>
              Country
              <input value="India" readOnly />
            </label>
            <button className="btn-primary" type="submit" disabled={savingAddress}>
              {savingAddress ? "Checking delivery..." : "Show restaurants"}
            </button>
          </form>
        </main>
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
          <span className="muted small">Delivering to {deliveryAddress.city}</span>
          <button className="btn-nav" onClick={handleChangeAddress}>
            Change address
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
          onClose={() => setShowSettings(false)}
        />
      )}
    </div>
  );
}
