const state = {
  menu: [],
  adminMenu: [],
  cart: JSON.parse(localStorage.getItem("gg-cart") || "[]"),
  user: null,
  activeDiet: "",
  activeCategory: "",
  sort: "",
  query: "",
  avoid: [],
  goal: "balanced",
  selectedTable: null,
  compare: new Set(),
  mealPlan: [],
  modalMode: "login",
  three: null,
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const money = (value) => `₹${Number(value).toFixed(0)}`;
const safe = (value = "") => String(value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]));
const today = () => new Date().toISOString().slice(0, 10);
const unsplashPhoto = (id) => `https://images.unsplash.com/${id}?auto=format&fit=crop&w=960&q=82`;
const FOOD_PHOTOS = {
  "garden paneer bowl": "photo-1546069901-ba9599a7e63c",
  "citrus chickpea salad": "photo-1512621776951-a57141f2eefd",
  "smoky tofu wrap": "photo-1626700051175-6818013e1d4f",
  "lemon herb chicken": "photo-1532550907401-a500c9a57435",
  "miso mushroom rice": "photo-1512058564366-18510be2db19",
  "avocado egg toast": "photo-1525351484163-7529414344d8",
  "berry oat jar": "photo-1756457168443-45c3680fc62e",
  "cocoa date bites": "photo-1606313564200-e75d5e30476c",
  "mango kefir smoothie": "photo-1505252585461-04db1eb84625",
  "sesame soba crunch": "photo-1569718212165-3a8278d5f624",
  "masala dosa with sambar": "photo-1791209135209-5fe1e8295b47",
  "idli & sambar": "photo-1589301760014-d929f3979dbc",
  "aloo paratha & curd": "photo-1683533743190-89c9b19f9ea6",
  "chicken tikka masala & rice": "photo-1603894584373-5ac82b2ae398",
  "dal makhani & jeera rice": "photo-1585937421612-70a008356fbe",
};
const FOOD_PHOTO_URLS = {
  "rajma chawal": "https://images.pexels.com/photos/12737912/pexels-photo-12737912.jpeg?auto=compress&cs=tinysrgb&w=960",
  "paneer tikka thali": "https://images.pexels.com/photos/28674559/pexels-photo-28674559.jpeg?auto=compress&cs=tinysrgb&w=960",
  "vegetable biryani & raita": "https://images.pexels.com/photos/38807031/pexels-photo-38807031/free-photo-of-delicious-indian-biryani-with-vegetables.jpeg?auto=compress&cs=tinysrgb&w=960",
  "palak paneer with roti": "https://images.pexels.com/photos/31249589/pexels-photo-31249589/free-photo-of-delicious-indian-palak-paneer-dish-top-view.jpeg?auto=compress&cs=tinysrgb&w=960",
};
let scrollRevealObserver;

function photoFor(item) {
  const uploaded = String(item?.image || "");
  if (/^\/uploads\/[a-f0-9]{32}\.(png|jpg|webp)$/i.test(uploaded)) return uploaded;
  const name = String(item?.name || "").toLowerCase();
  const photoUrl = FOOD_PHOTO_URLS[name];
  const id = FOOD_PHOTOS[name];
  return photoUrl || (id ? unsplashPhoto(id) : "");
}

function foodPhotoMarkup(item, imageClass, fallbackClass) {
  const photo = photoFor(item);
  const image = photo
    ? `<img class="${imageClass}" src="${safe(photo)}" alt="${safe(item.name)}" loading="lazy" decoding="async">`
    : "";
  const fallback = String(item?.image || "").startsWith("/uploads/") ? "🍽️" : item.image || "🍽️";
  return `${image}<span class="photo-fallback ${fallbackClass}" role="img" aria-label="${safe(item.name)}"${photo ? " hidden" : ""}>${safe(fallback)}</span>`;
}

function bindFoodPhotoFallbacks(root = document) {
  $$("img.food-photo", root).forEach((image) => {
    let failed = false;
    const showFallback = () => {
      if (failed) return;
      failed = true;
      image.hidden = true;
      if (image.nextElementSibling) image.nextElementSibling.hidden = false;
    };
    image.addEventListener("error", showFallback, { once: true });
    if (image.complete && !image.naturalWidth) showFallback();
  });
}

function observeScrollReveals() {
  scrollRevealObserver?.disconnect();
  const elements = $$(".scroll-depth-reveal");
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) {
    elements.forEach((element) => element.classList.add("is-visible"));
    return;
  }
  scrollRevealObserver = new IntersectionObserver((entries, observer) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("is-visible");
      observer.unobserve(entry.target);
    });
  }, { threshold: 0.12, rootMargin: "0px 0px -32px 0px" });
  elements.forEach((element) => scrollRevealObserver.observe(element));
}

function bindCardTilt(root) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches ||
      !window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  $$(".food-card", root).forEach((card) => {
    card.addEventListener("pointermove", (event) => {
      if (event.pointerType !== "mouse" && event.pointerType !== "pen") return;
      const bounds = card.getBoundingClientRect();
      const x = (event.clientX - bounds.left) / bounds.width - 0.5;
      const y = (event.clientY - bounds.top) / bounds.height - 0.5;
      card.style.setProperty("--tilt-x", `${(-y * 4).toFixed(2)}deg`);
      card.style.setProperty("--tilt-y", `${(x * 5).toFixed(2)}deg`);
    });
    card.addEventListener("pointerleave", () => {
      card.style.removeProperty("--tilt-x");
      card.style.removeProperty("--tilt-y");
    });
  });
}

function initializeScrollDepth() {
  const scene = $("#scroll-depth-scene");
  if (!scene || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const objects = $$(".depth-object", scene);
  let scheduled = false;
  const update = () => {
    scheduled = false;
    const scroll = window.scrollY;
    objects.forEach((object, index) => {
      const phase = scroll * 0.0012 + index * 1.8;
      const direction = index ? -1 : 1;
      object.style.transform = `translate3d(0, ${Math.sin(phase) * 24}px, 0) rotateX(${Math.sin(phase * 0.7) * 13}deg) rotateY(${Math.cos(phase * 0.7) * 16}deg) rotateZ(${scroll * 0.008 * direction}deg)`;
    });
  };
  window.addEventListener("scroll", () => {
    if (scheduled) return;
    scheduled = true;
    window.requestAnimationFrame(update);
  }, { passive: true });
  update();
}

async function api(url, options = {}) {
  const headers = {
    ...(typeof FormData !== "undefined" && options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers || {}),
  };
  const response = await fetch(url, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || `Request failed (${response.status})`);
  return data;
}

function toast(message, type = "success") {
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  element.textContent = message;
  $("#toast-region").append(element);
  setTimeout(() => element.remove(), 3700);
}

function openModal(html) {
  $("#modal-content").innerHTML = html;
  bindFoodPhotoFallbacks($("#modal-content"));
  $("#modal-backdrop").hidden = false;
  document.body.style.overflow = "hidden";
}

function closeModal() {
  $("#modal-backdrop").hidden = true;
  document.body.style.overflow = "";
}

function saveCart() {
  localStorage.setItem("gg-cart", JSON.stringify(state.cart));
  renderCart();
}

function addToCart(item, instructions = "") {
  const existing = state.cart.find((line) => line.id === item.id && line.instructions === instructions);
  if (existing) existing.quantity = Math.min(20, existing.quantity + 1);
  else state.cart.push({ id: item.id, name: item.name, category: item.category, image: item.image, price: item.price, quantity: 1, instructions });
  saveCart();
  toast(`${item.name} added to your bag.`);
}

function renderCart() {
  const count = state.cart.reduce((sum, line) => sum + line.quantity, 0);
  $("#cart-count").textContent = count;
  $("#drawer-count").textContent = count ? `(${count})` : "";
  const lines = $("#cart-lines");
  if (!state.cart.length) {
    lines.innerHTML = '<div class="empty-state">Your bag is taking a little breather.<br>Find something lovely on the menu.</div>';
    $("#cart-checkout").innerHTML = '<a class="button button-dark button-full" href="#menu">Explore the menu <span>↗</span></a>';
    return;
  }
  lines.innerHTML = state.cart.map((line, index) => `
    <div class="cart-line">
      <span class="cart-line-photo-frame">${foodPhotoMarkup(line, "food-photo", "cart-line-emoji")}</span>
      <div><strong>${safe(line.name)}</strong><small>${money(line.price)} · ${safe(line.instructions || "As served")}</small>
        <div class="quantity-control"><button data-cart-action="minus" data-index="${index}" aria-label="Decrease quantity">−</button><span>${line.quantity}</span><button data-cart-action="plus" data-index="${index}" aria-label="Increase quantity">＋</button><button data-cart-action="remove" data-index="${index}" aria-label="Remove item">Remove</button></div>
      </div><span class="cart-line-price">${money(line.price * line.quantity)}</span>
    </div>`).join("");
  bindFoodPhotoFallbacks(lines);
  const subtotal = state.cart.reduce((sum, line) => sum + line.price * line.quantity, 0);
  $("#cart-checkout").innerHTML = `
    <label>Order for <select id="order-mode"><option value="takeaway">Takeaway</option><option value="dine-in">Dine-in</option><option value="delivery">Delivery</option></select></label>
    <label id="delivery-address-label" hidden>Delivery address<input id="delivery-address" maxlength="300" placeholder="Street, area, city"></label>
    <label id="dine-table-label" hidden>Table number<input id="dine-table" maxlength="8" placeholder="Choose a table in the booking area"></label>
    <label>Coupon code (optional)<input id="coupon-code" maxlength="30" placeholder="Try WELCOME10"></label>
    <div class="cart-summary"><span>Subtotal</span><strong>${money(subtotal)}</strong></div>
    <div class="cart-summary"><span>Tax estimate · 5%</span><strong>${money(subtotal * 0.05)}</strong></div>
    <div class="cart-summary cart-total"><span>Estimated total</span><strong>${money(subtotal * 1.05)}</strong></div>
    <button class="button button-dark button-full" id="place-order">Place order <span>↗</span></button>
    <small class="fine-print">The server recalculates pricing and validates availability. Payment is not processed online in this demo.</small>`;
}

function renderMenu(items = state.menu) {
  const grid = $("#menu-grid");
  const featured = $("#menu-featured");
  if (!items.length) {
    scrollRevealObserver?.disconnect();
    featured.hidden = true;
    featured.innerHTML = "";
    grid.innerHTML = '<div class="empty-state">Nothing on the menu matches those filters. Try another ingredient or preference.</div>';
    return;
  }
  const featuredItem = items.length > 1 ? items[0] : null;
  if (featuredItem) {
    const ingredients = featuredItem.ingredients.slice(0, 4);
    featured.hidden = false;
    featured.innerHTML = `<article class="menu-feature-card scroll-depth-reveal">
      <div class="menu-feature-art" aria-label="${safe(featuredItem.name)} featured dish photography">
        <span class="menu-art-kicker">THE INGREDIENT BALLET</span>
        <span class="menu-ingredient-note note-one">${safe(ingredients[0] || "Fresh herbs")}</span>
        <span class="menu-ingredient-note note-two">${safe(ingredients[1] || "Seasonal produce")}</span>
        <span class="menu-ingredient-note note-three">${safe(ingredients[2] || "Warm spices")}</span>
        ${foodPhotoMarkup(featuredItem, "food-photo menu-feature-photo", "menu-feature-emoji")}
        <span class="menu-art-caption">FRESHLY PREPARED · ${featuredItem.prep} MIN</span>
      </div>
      <div class="menu-feature-copy">
        <div class="menu-feature-topline"><span class="section-kicker">MENU SPOTLIGHT · ${safe(featuredItem.category)}</span><span class="menu-feature-rating">✦ ${featuredItem.average_rating || "New"}</span></div>
        <h3>${safe(featuredItem.name)}</h3>
        <p>${safe(featuredItem.description)}</p>
        <div class="menu-feature-nutrition"><span>${featuredItem.nutrition.calories} kcal*</span><span>${featuredItem.nutrition.protein}g protein</span><span>${featuredItem.nutrition.fibre}g fibre</span></div>
        <div class="menu-feature-footer"><div><strong>${money(featuredItem.price)}</strong><small>${safe(featuredItem.portion)} · estimated nutrition</small></div><div class="menu-feature-actions"><button class="button button-line" data-feature-details="${featuredItem.id}">Explore dish</button><button class="button button-dark" data-feature-add="${featuredItem.id}">Add to bag <span>＋</span></button></div></div>
      </div>
    </article>`;
    $("[data-feature-details]", featured).addEventListener("click", () => showDish(featuredItem.id));
    $("[data-feature-add]", featured).addEventListener("click", () => addToCart(featuredItem));
  } else {
    featured.hidden = true;
    featured.innerHTML = "";
  }
  const menuItems = featuredItem ? items.slice(1) : items;
  grid.innerHTML = menuItems.map((item) => {
    const n = item.nutrition;
    return `<article class="food-card scroll-depth-reveal">
      <div class="food-image">${foodPhotoMarkup(item, "food-photo", "food-emoji")}<span class="food-tag">${safe(item.category)}</span><button class="compare-check" data-compare="${item.id}" aria-label="Compare ${safe(item.name)}" title="Add to compare">${state.compare.has(item.id) ? "✓" : "↔"}</button></div>
      <div class="food-content">
        <div class="food-meta"><span>${safe(item.portion)} · ${item.prep} min</span><span>✦ ${item.average_rating ? item.average_rating : "Fresh"}</span></div>
        <h3>${safe(item.name)}</h3><p>${safe(item.description)}</p>
        <div class="nutrition-tags"><span>${n.calories} kcal*</span><span>${n.protein}g protein</span><span>${n.fibre}g fibre</span></div>
        <div class="dietary-tags">${item.dietary.map((tag) => `<span>${safe(tag)}</span>`).join("")}</div>
        <div class="allergen-line">${item.allergens.length ? `⚑ Contains: ${item.allergens.map(safe).join(", ")}` : "No listed major allergens"}${item.allergens.length && item.allergens.some((a) => state.avoid.some((v) => a.toLowerCase().includes(v.toLowerCase()))) ? " · ⚠ Matches your avoid list" : ""}</div>
        <div class="card-bottom"><strong>${money(item.price)}</strong><div class="card-buttons"><button data-detail="${item.id}">Details</button><button class="add-button" data-add="${item.id}">Add ＋</button></div></div>
      </div>
    </article>`;
  }).join("");
  bindFoodPhotoFallbacks(featured);
  bindFoodPhotoFallbacks(grid);
  observeScrollReveals();
  bindCardTilt(grid);
}

function updateMenu() {
  const params = new URLSearchParams();
  if (state.query) params.set("q", state.query);
  if (state.activeDiet) params.set("dietary", state.activeDiet);
  if (state.activeCategory) params.set("category", state.activeCategory);
  if (state.sort) params.set("sort", state.sort);
  if (state.avoid.length) params.set("avoid", state.avoid.join(","));
  api(`/api/menu?${params}`).then(({ items }) => {
    state.menu = items;
    renderMenu(items);
    fillPlannerSelect();
    renderCompareOptions();
  }).catch((error) => {
    $("#menu-grid").innerHTML = `<div class="empty-state">${safe(error.message)}<br>Start the app using the local run instructions.</div>`;
  });
}

function showDish(itemId) {
  const item = state.menu.find((entry) => entry.id === Number(itemId));
  if (!item) return;
  const n = item.nutrition;
  const maxes = { calories: 800, protein: 50, carbs: 90, fat: 35, fibre: 20, sodium: 1500 };
  const nutrients = [
    ["Calories", n.calories, "kcal", maxes.calories], ["Protein", n.protein, "g", maxes.protein],
    ["Carbs", n.carbs, "g", maxes.carbs], ["Total fat", n.fat, "g", maxes.fat],
    ["Saturated fat", n.satFat, "g", 20], ["Fibre", n.fibre, "g", maxes.fibre],
    ["Sugar", n.sugar, "g", 50], ["Sodium", n.sodium, "mg", maxes.sodium],
  ];
  openModal(`<div class="detail-hero"><div class="detail-emoji">${foodPhotoMarkup(item, "food-photo detail-food-photo", "detail-emoji-fallback")}</div><div><span class="section-kicker">${safe(item.category)} · ${item.prep} MIN</span><h2 id="modal-title">${safe(item.name)}</h2><small>${safe(item.portion)} serving · ${money(item.price)}</small></div></div>
    <p>${safe(item.description)}</p>
    <div class="modal-section"><h4>Nutrition per serving · estimated</h4><div class="nutrition-grid">${nutrients.map(([label, amount, unit]) => `<div class="nutrition-cell"><strong>${amount}<small>${unit}</small></strong><span>${label}</span></div>`).join("")}</div>
      ${nutrients.slice(1).map(([label, amount, unit, max]) => `<div class="progress-row"><span>${label}</span><div class="progress-track"><i style="width:${Math.min(100, amount / max * 100)}%"></i></div><span>${amount}${unit}</span></div>`).join("")}</div>
    <div class="modal-section"><h4>Ingredient transparency</h4><div class="ingredient-list">${item.ingredients.map((ingredient) => `${safe(ingredient)}${item.optional_ingredients.includes(ingredient) ? " (optional)" : ""}`).join(" · ")}</div>
      ${item.optional_ingredients.length ? `<label class="remove-optional"><input type="checkbox" id="remove-optional"> Leave off optional ${item.optional_ingredients.map(safe).join(", ")}</label>` : ""}</div>
    <div class="modal-section"><h4>Allergen notes</h4><div class="allergen-list">${item.allergens.length ? `⚑ Listed: ${item.allergens.map(safe).join(", ")}` : "No common allergens listed from the recipe."}<br><small>Kitchen cross-contact is possible. Please confirm with our team if you have an allergy.</small></div></div>
    <div class="modal-section"><h4>Good to know</h4><div class="allergen-list">${item.dietary.map(safe).join(" · ") || "A lovely plate"}<br>Nutrition is estimated per serving based on recipe ingredients and is not medically precise.</div></div>
    <button class="button button-dark button-full" id="detail-add" data-id="${item.id}">Add to bag · ${money(item.price)} <span>＋</span></button>`);
  $("#detail-add").addEventListener("click", () => {
    const instruction = $("#remove-optional")?.checked ? `No ${item.optional_ingredients.join(", ")}` : "";
    addToCart(item, instruction);
    closeModal();
  });
}

function renderCompareOptions() {
  $("#compare-select").innerHTML = state.menu.map((item) =>
    `<button class="compare-pill ${state.compare.has(item.id) ? "selected" : ""}" data-compare="${item.id}">${safe(item.image)} ${safe(item.name)}</button>`).join("");
  renderCompare();
}

function renderCompare() {
  const selected = state.menu.filter((item) => state.compare.has(item.id)).slice(0, 3);
  const result = $("#compare-result");
  if (selected.length < 2) {
    result.innerHTML = '<p class="empty-state">Choose two or three plates from the menu to compare.</p>';
    return;
  }
  const rows = [
    ["Price", (item) => money(item.price)], ["Per serving", (item) => item.portion],
    ["Calories*", (item) => `${item.nutrition.calories} kcal`], ["Protein", (item) => `${item.nutrition.protein} g`],
    ["Carbohydrates", (item) => `${item.nutrition.carbs} g`], ["Fibre", (item) => `${item.nutrition.fibre} g`],
    ["Fat", (item) => `${item.nutrition.fat} g`], ["Sodium", (item) => `${item.nutrition.sodium} mg`],
    ["Ingredients", (item) => item.ingredients.join(", ")], ["Listed allergens", (item) => item.allergens.join(", ") || "None listed"],
  ];
  result.innerHTML = `<div class="compare-table-wrap"><table class="compare-table"><thead><tr><th>Per serving</th>${selected.map((item) => `<th>${safe(item.image)} ${safe(item.name)}</th>`).join("")}</tr></thead><tbody>${rows.map(([label, getter]) => `<tr><td>${label}</td>${selected.map((item) => `<td>${safe(getter(item))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

async function loadRecommendations() {
  const avoids = [...document.querySelectorAll("#allergen-panel input:checked")].map((input) => input.value);
  const dietary = state.activeDiet;
  try {
    const data = await api(`/api/recommendations?goal=${encodeURIComponent(state.goal)}&avoid=${encodeURIComponent(avoids.join(","))}&dietary=${encodeURIComponent(dietary)}`);
    $("#recommend-results").innerHTML = data.items.length
      ? data.items.map(({ item, reason }) => `<div class="recommend-result"><span class="recommend-result-photo">${foodPhotoMarkup(item, "food-photo", "recommend-photo-emoji")}</span><span><strong>${safe(item.name)}</strong><br>${safe(reason)}</span><button data-add="${item.id}">Add · ${money(item.price)}</button></div>`).join("")
      : '<p class="empty-state">No plates fit all those filters yet. Try loosening one preference.</p>';
    bindFoodPhotoFallbacks($("#recommend-results"));
  } catch (error) {
    toast(error.message, "error");
  }
}

function updateUserUI() {
  const button = $("#account-button");
  if (!state.user) {
    button.textContent = "Sign in";
  } else if (state.user.role === "customer") {
    button.textContent = state.user.full_name.split(" ")[0];
  } else if (["owner", "super_admin"].includes(state.user.role)) {
    button.textContent = "Owner workspace";
  } else if (["restaurant_admin", "restaurant_manager"].includes(state.user.role)) {
    button.textContent = "Admin workspace";
  } else {
    button.textContent = "Employee workspace";
  }
}

function openAuth(mode = "login") {
  state.modalMode = mode;
  const registering = mode === "register";
  const bootstrap = mode === "admin" || mode === "owner";
  const needsName = registering || bootstrap;
  const admin = mode === "admin";
  const owner = mode === "owner";
  openModal(`<span class="section-kicker">${bootstrap ? "RESTAURANT WORKSPACE" : "A SEAT AT OUR TABLE"}</span>
    <h2 id="modal-title">${admin ? "Set up your admin." : owner ? "Set up the owner account." : registering ? "Make yourself at home." : "Welcome back."}</h2>
    <p>${admin ? "Create an administrator account using the private admin setup key." : owner ? "Create the restaurant’s master account using the private owner setup key." : registering ? "Create a customer account to order, book and save meal plans." : "Choose the account type you were assigned when your account was created."}</p>
    <form class="modal-form" id="auth-form">
      ${needsName ? '<label>Your name<input name="full_name" required minlength="2" maxlength="100" autocomplete="name"></label>' : ""}
      ${mode === "login" ? '<label>Login as<select name="login_as"><option value="customer">Customer</option><option value="employee">Employee</option><option value="admin">Admin</option><option value="owner">Owner</option></select></label>' : ""}
      <label>Email address<input name="email" type="email" required maxlength="254" autocomplete="email"></label>
      <label>Password<input name="password" type="password" required minlength="10" maxlength="128" autocomplete="${needsName ? "new-password" : "current-password"}"></label>
      ${bootstrap ? `<label>Private ${admin ? "admin" : "owner"} setup key<input name="bootstrap_key" type="password" required autocomplete="off"></label>` : ""}
      <button class="button button-dark button-full" type="submit">${admin ? "Create administrator" : owner ? "Create owner account" : registering ? "Create customer account" : "Sign in"} <span>↗</span></button>
      ${mode === "login" || registering ? '<div class="auth-divider"><span>or</span></div><a class="google-signin" id="google-signin" href="/api/auth/google"><span class="google-mark" aria-hidden="true">G</span>Continue with Google</a>' : ""}
    </form>
    ${!bootstrap ? `<p class="auth-switch-row">${registering ? "Already have an account?" : "New around here?"} <button class="auth-switch" id="auth-switch">${registering ? "Sign in" : "Create a customer account"}</button></p>` : ""}
    ${mode === "login" ? '<div class="admin-section"><button class="auth-switch" id="admin-setup">Set up administrator</button><button class="auth-switch" id="owner-setup">Set up owner account</button></div>' : ""}
    ${bootstrap ? '<div class="admin-section"><button class="auth-switch" id="back-to-login">Back to sign in</button></div>' : ""}`);
  $("#auth-form").addEventListener("submit", submitAuth);
  const loginAs = $('#auth-form [name="login_as"]');
  const googleSignin = $("#google-signin");
  if (loginAs && googleSignin) {
    const updateGoogleVisibility = () => {
      googleSignin.hidden = loginAs.value !== "customer";
    };
    loginAs.addEventListener("change", updateGoogleVisibility);
    updateGoogleVisibility();
  }
  $("#auth-switch")?.addEventListener("click", () => openAuth(registering ? "login" : "register"));
  $("#admin-setup")?.addEventListener("click", () => openAuth("admin"));
  $("#owner-setup")?.addEventListener("click", () => openAuth("owner"));
  $("#back-to-login")?.addEventListener("click", () => openAuth("login"));
}

async function submitAuth(event) {
  event.preventDefault();
  const form = Object.fromEntries(new FormData(event.currentTarget).entries());
  const mode = state.modalMode;
  const endpoint = {
    login: "/api/auth/login",
    register: "/api/auth/register",
    admin: "/api/auth/bootstrap-admin",
    owner: "/api/auth/bootstrap-owner",
  }[mode];
  const button = $("button[type=submit]", event.currentTarget);
  button.disabled = true;
  try {
    const result = await api(endpoint, { method: "POST", body: JSON.stringify(form) });
    state.user = result.user;
    updateUserUI();
    closeModal();
    toast(`Good to see you, ${state.user.full_name.split(" ")[0]}.`);
    if (state.user.role !== "customer") openAccount();
    else loadMealPlan();
  } catch (error) {
    toast(error.message, "error");
    button.disabled = false;
  }
}

async function openAccount() {
  if (!state.user) {
    openAuth("login");
    return;
  }
  const isAdmin = ["owner", "super_admin", "restaurant_admin", "restaurant_manager"].includes(state.user.role);
  const isEmployee = ["employee", "receptionist", "chef", "kitchen_staff", "waiter", "cashier", "inventory_manager", "hr_manager"].includes(state.user.role);
  openModal(`<span class="section-kicker">${isAdmin ? "RESTAURANT WORKSPACE" : "YOUR GATHER & GRAIN"}</span>
    <h2 id="modal-title">Hello, ${safe(state.user.full_name.split(" ")[0])}.</h2><p>${safe(state.user.email)} · ${safe(state.user.role.replaceAll("_", " "))}</p>
    <div id="account-content"><p>Getting your details…</p></div><button class="button button-line button-full" id="signout-button">Sign out</button>`);
  $("#signout-button").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST", body: "{}" }).catch(() => {});
    state.user = null;
    updateUserUI();
    closeModal();
    toast("You are signed out.");
  });
  if (isAdmin) loadAdminDashboard();
  else if (isEmployee) loadEmployeeAccount();
  else loadCustomerAccount();
}

async function loadEmployeeAccount() {
  try {
    const [profile, work] = await Promise.all([api("/api/employees/me"), api("/api/employees/me/work")]);
    const employee = profile.employee;
    $("#account-content").innerHTML = `
      <div class="admin-section"><h3>Your employment details</h3>
        <div class="admin-grid">
          <div class="stat-card"><strong>${safe(employee.employee_code)}</strong><small>Employee ID</small></div>
          <div class="stat-card"><strong>${safe(employee.role.replaceAll("_", " "))}</strong><small>Role</small></div>
          <div class="stat-card"><strong>${safe(employee.department)}</strong><small>Department</small></div>
          <div class="stat-card"><strong>${money(employee.salary)}</strong><small>Monthly salary</small></div>
        </div>
        <p>${safe(employee.employment_type)} · Joined ${safe(employee.joined_on || "date not recorded")} · ${safe(employee.phone || "No phone on file")}</p>
      </div>
      <div class="admin-section"><h3>Time worked</h3><p>${employee.hours_this_month} hours this month · ${work.hours_in_recent_sessions} hours in recent sessions</p>
        <p>${work.active_session ? `Clocked in since ${safe(work.active_session.clock_in.replace("T", " ").slice(0, 16))}` : "You are currently clocked out."}</p>
        <button class="button button-dark" id="employee-clock" data-action="${work.active_session ? "clock-out" : "clock-in"}">${work.active_session ? "Clock out" : "Clock in"}</button>
      </div>
      <div class="admin-section"><h3>Recent work sessions</h3><div class="admin-list">${work.sessions.length ? work.sessions.map((session) => `<div class="admin-list-row"><span>${safe(session.clock_in.replace("T", " ").slice(0, 16))}${session.clock_out ? ` – ${safe(session.clock_out.replace("T", " ").slice(11, 16))}` : " · in progress"}${session.adjustment_note ? `<small> · ${safe(session.adjustment_note)}</small>` : ""}</span><strong>${session.clock_out ? `${(session.minutes_worked / 60).toFixed(2)} h` : "Active"}</strong></div>`).join("") : "<p>No work sessions yet.</p>"}</div></div>`;
    $("#employee-clock").addEventListener("click", async (event) => {
      const action = event.currentTarget.dataset.action;
      try {
        await api(`/api/employees/me/${action}`, { method: "POST", body: "{}" });
        toast(action === "clock-in" ? "You are clocked in." : "Your work session is saved.");
        loadEmployeeAccount();
      } catch (error) {
        toast(error.message, "error");
      }
    });
  } catch (error) {
    $("#account-content").innerHTML = `<p>${safe(error.message)}</p>`;
  }
}

async function loadCustomerAccount() {
  try {
    const [orders, reservations] = await Promise.all([api("/api/orders/mine"), api("/api/reservations/mine")]);
    $("#account-content").innerHTML = `<div class="admin-section"><h3>Recent orders</h3>${orders.orders.length ? orders.orders.slice(0, 5).map((order) => `<div class="admin-list-row"><span>${safe(order.reference)} · ${safe(order.status)}</span><strong>${money(order.total)}</strong></div>`).join("") : "<p>No orders yet. Your first lovely meal is waiting.</p>"}</div>
      <div class="admin-section"><h3>Your reservations</h3>${reservations.reservations.length ? reservations.reservations.slice(0, 5).map((booking) => `<div class="admin-list-row"><span>${safe(booking.reference)} · ${safe(booking.starts_at.slice(0, 16).replace("T", " "))} · ${safe(booking.table_label)}</span><strong>${safe(booking.status)}</strong></div>`).join("") : "<p>No reservations yet.</p>"}</div>`;
  } catch (error) {
    $("#account-content").innerHTML = `<p>${safe(error.message)}</p>`;
  }
}

async function loadAdminDashboard() {
  try {
    const [dashboard, inventory, employees, demand, menuData] = await Promise.all([
      api("/api/admin/dashboard"), api("/api/inventory"), api("/api/admin/employees"),
      api("/api/admin/forecast"), api("/api/menu"),
    ]);
    state.adminMenu = menuData.items;
    $("#account-content").innerHTML = `
      <div class="admin-section"><h3>Today at a glance</h3><div class="admin-grid">
        ${Object.entries({"Orders today":dashboard.stats.orders_today,"Revenue today":money(dashboard.stats.revenue_today),"Revenue this month":money(dashboard.stats.revenue_month),"Open orders":dashboard.stats.open_orders,"Reservations":dashboard.stats.active_reservations,"Customers":dashboard.stats.customers,"Team members":dashboard.stats.employees,"Low-stock items":dashboard.stats.low_stock}).map(([label,value]) => `<div class="stat-card"><strong>${safe(value)}</strong><small>${label}</small></div>`).join("")}
      </div></div>
      <div class="admin-section"><h3>Kitchen queue</h3><div class="admin-list">${dashboard.recent_orders.length ? dashboard.recent_orders.map((order) => `<div class="admin-list-row"><span>${safe(order.reference)} · ${safe(order.status)}</span><span>${money(order.total)} ${["placed","confirmed","preparing","ready"].includes(order.status) ? `<button data-admin-order="${order.reference}">Advance</button>` : ""}</span></div>`).join("") : "<p>New orders will show here.</p>"}</div></div>
      <div class="admin-section"><h3>Stock watch</h3><div class="admin-list">${inventory.items.filter((item) => item.low_stock || item.expiring_soon).slice(0,6).map((item) => `<div class="admin-list-row"><span>${safe(item.name)} · ${item.quantity} ${safe(item.unit)}${item.low_stock ? " · Low" : ""}${item.expiring_soon ? " · Expiring" : ""}</span><button data-stock-id="${item.id}" data-stock-name="${safe(item.name)}">Adjust</button></div>`).join("") || "<p>Nothing needs attention right now.</p>"}</div></div>
      <div class="admin-section"><h3>Menu dishes</h3><div class="admin-list">${state.adminMenu.map((item) => `<div class="admin-list-row"><span>${safe(item.name)} · ${safe(item.category)}<br><small>${money(item.price)} · ${item.nutrition.calories} kcal*</small></span><button data-edit-dish="${item.id}">Edit</button></div>`).join("") || "<p>No available dishes yet.</p>"}</div></div>
      <div class="admin-section"><h3>Demand outlook · next 7 days</h3><div class="admin-list">${demand.demand.slice(0,5).map((item) => `<div class="admin-list-row"><span>${safe(item.name)} <small>(${item.sold_last_28_days} sold in 28 days)</small></span><strong>${item.suggested_next_7_days} suggested</strong></div>`).join("")}</div><p>${safe(demand.note)}</p><p>Estimated wait: ${demand.waiting_minutes} min · ${demand.pending_orders} open orders · ${demand.active_kitchen_staff} kitchen staff</p></div>
      <div class="admin-section"><h3>Team · salary & hours this month</h3><div class="admin-list">${employees.employees.map((employee) => `<div class="admin-list-row"><span>${safe(employee.name)} · ${safe(employee.department)}<br><small>${safe(employee.role.replaceAll("_"," "))} · ${employee.hours_this_month} hours · ${money(employee.salary)}/month</small></span><span class="card-buttons"><button data-employee-work="${employee.id}">Work log</button><button data-employee-salary="${employee.id}" data-employee-name="${safe(employee.name)}" data-salary="${employee.salary}">Salary</button></span></div>`).join("")}</div></div>
      <div class="admin-section"><h3>Quick actions</h3><div class="card-buttons"><button id="admin-add-employee">Add employee</button><button id="admin-add-dish">Add a dish</button><button id="admin-add-expense">Record expense</button><button id="admin-daily-close">Daily close report</button></div><div id="admin-action-result"></div></div>`;
    $$("[data-admin-order]").forEach((button) => button.addEventListener("click", () => advanceOrder(button.dataset.adminOrder)));
    $$("[data-stock-id]").forEach((button) => button.addEventListener("click", () => adjustStock(button.dataset.stockId, button.dataset.stockName)));
    $$("[data-edit-dish]").forEach((button) => button.addEventListener("click", () => showMenuItemForm(button.dataset.editDish)));
    $$("[data-employee-work]").forEach((button) => button.addEventListener("click", () => showEmployeeWork(button.dataset.employeeWork)));
    $$("[data-employee-salary]").forEach((button) => button.addEventListener("click", () => showSalaryForm(button.dataset.employeeSalary, button.dataset.employeeName, button.dataset.salary)));
    $("#admin-add-employee").addEventListener("click", showAddEmployeeForm);
    $("#admin-add-dish").addEventListener("click", () => showMenuItemForm());
    $("#admin-add-expense").addEventListener("click", showExpenseForm);
    $("#admin-daily-close").addEventListener("click", showDailyClose);
  } catch (error) {
    $("#account-content").innerHTML = `<p>${safe(error.message)}</p>`;
  }
}

async function advanceOrder(reference) {
  try {
    const { orders } = await api("/api/orders");
    const order = orders.find((entry) => entry.reference === reference);
    if (!order) throw new Error("Order is no longer in the active queue.");
    const next = { placed: "confirmed", confirmed: "preparing", preparing: "ready", ready: order.mode === "delivery" ? "out_for_delivery" : "served" }[order.status];
    if (!next) return;
    await api(`/api/orders/${order.id}/status?status=${next}`, { method: "PATCH" });
    toast(`${reference} moved to ${next.replaceAll("_", " ")}.`);
    loadAdminDashboard();
  } catch (error) { toast(error.message, "error"); }
}

function adjustStock(id, name) {
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="stock-form"><label>Stock adjustment for ${safe(name)} (positive to add, negative to reduce)<input type="number" step="0.01" name="change" required></label><label>Reason<input name="reason" minlength="3" maxlength="200" required></label><button class="button button-dark">Save adjustment</button></form>`;
  $("#stock-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try { await api(`/api/inventory/${id}`, { method: "PATCH", body: JSON.stringify({ change: Number(data.change), reason: data.reason }) }); toast("Stock adjustment saved."); loadAdminDashboard(); }
    catch (error) { toast(error.message, "error"); }
  });
}

function showAddEmployeeForm() {
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="employee-form">
    <div class="admin-form-row"><label>Employee name<input name="name" required minlength="2" maxlength="100"></label><label>Employee ID<input name="employee_code" required minlength="2" maxlength="30"></label></div>
    <div class="admin-form-row"><label>Work email<input name="email" type="email" required maxlength="254"></label><label>Temporary password<input name="password" type="password" required minlength="10" maxlength="128"></label></div>
    <div class="admin-form-row"><label>Role<select name="role"><option value="employee">Employee</option><option value="chef">Chef</option><option value="kitchen_staff">Kitchen staff</option><option value="waiter">Waiter</option><option value="cashier">Cashier</option><option value="receptionist">Receptionist</option><option value="inventory_manager">Inventory manager</option><option value="hr_manager">HR manager</option></select></label><label>Department<input name="department" required maxlength="60" placeholder="Kitchen, Service…"></label></div>
    <div class="admin-form-row"><label>Monthly salary (₹)<input name="salary" type="number" min="0" required></label><label>Phone<input name="phone" type="tel" maxlength="30"></label></div>
    <label>Employment type<select name="employment_type"><option>Full-time</option><option>Part-time</option><option>Contract</option></select></label>
    <button class="button button-dark">Create employee account</button>
    <small class="fine-print">Share the temporary password privately. The employee can clock in and view their own employment details after signing in.</small>
  </form>`;
  $("#employee-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      await api("/api/admin/employees", { method: "POST", body: JSON.stringify({ ...data, salary: Number(data.salary) }) });
      toast("Employee account created.");
      loadAdminDashboard();
    } catch (error) {
      toast(error.message, "error");
    }
  });
}

function showSalaryForm(employeeId, name, salary) {
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="salary-form">
    <h4>Update salary · ${safe(name)}</h4>
    <label>New monthly salary (₹)<input name="salary" type="number" min="0" value="${safe(salary)}" required></label>
    <label>Reason for change<input name="reason" minlength="3" maxlength="250" required placeholder="Annual review, promotion…"></label>
    <button class="button button-dark">Save salary change</button>
  </form>`;
  $("#salary-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      await api(`/api/admin/employees/${employeeId}/salary`, { method: "PATCH", body: JSON.stringify({ salary: Number(data.salary), reason: data.reason }) });
      toast("Salary updated and change recorded.");
      loadAdminDashboard();
    } catch (error) {
      toast(error.message, "error");
    }
  });
}

async function showEmployeeWork(employeeId) {
  try {
    const { sessions } = await api(`/api/admin/work-sessions?employee_id=${employeeId}`);
    $("#admin-action-result").innerHTML = `<div class="admin-section"><h4>Work sessions</h4><div class="admin-list">${sessions.length ? sessions.map((session) => `<div class="admin-list-row"><span>${safe(session.clock_in.replace("T", " ").slice(0, 16))}${session.clock_out ? ` – ${safe(session.clock_out.replace("T", " ").slice(11, 16))}` : " · in progress"}<small>${session.adjustment_note ? `Adjustment: ${safe(session.adjustment_note)}` : ""}</small></span><span>${session.clock_out ? `${session.hours_worked} h <button data-adjust-session="${session.id}" data-session-hours="${session.hours_worked}">Edit hours</button>` : "Clocked in"}</span></div>`).join("") : "<p>No tracked work sessions yet.</p>"}</div></div>`;
    $$("[data-adjust-session]").forEach((button) => button.addEventListener("click", () => showHoursForm(button.dataset.adjustSession, button.dataset.sessionHours)));
  } catch (error) {
    toast(error.message, "error");
  }
}

function showHoursForm(sessionId, hours) {
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="hours-form">
    <h4>Correct recorded work time</h4>
    <label>Hours worked<input name="hours" type="number" min="0.02" max="24" step="0.01" value="${safe(hours)}" required></label>
    <label>Reason for correction<input name="reason" minlength="3" maxlength="250" required></label>
    <button class="button button-dark">Save correction</button>
  </form>`;
  $("#hours-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      await api(`/api/admin/work-sessions/${sessionId}`, { method: "PATCH", body: JSON.stringify({ hours: Number(data.hours), reason: data.reason }) });
      toast("Work hours corrected and recorded.");
      loadAdminDashboard();
    } catch (error) {
      toast(error.message, "error");
    }
  });
}

function showMenuItemForm(itemId = null) {
  const item = itemId ? state.adminMenu.find((entry) => entry.id === Number(itemId)) : null;
  if (itemId && !item) {
    toast("That menu item is no longer available. Refresh the workspace and try again.", "error");
    return;
  }
  const nutritionFields = [
    ["calories", "Calories", "kcal"], ["protein", "Protein", "g"],
    ["carbs", "Carbohydrates", "g"], ["fat", "Total fat", "g"],
    ["satFat", "Saturated fat", "g"], ["fibre", "Fibre", "g"],
    ["sugar", "Sugar", "g"], ["sodium", "Sodium", "mg"],
  ];
  const preview = item ? photoFor(item) : "";
  const fallback = item?.image?.startsWith("/uploads/") ? "🍽️" : item?.image || "🍽️";
  const recipe = (item?.recipe || []).map(([ingredient, amount]) => `${ingredient}: ${amount}`).join("\n");
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="dish-form">
    <h4>${item ? `Edit dish · ${safe(item.name)}` : "Add a dish"}</h4>
    <div class="admin-form-row"><label>Dish name<input name="name" required minlength="2" maxlength="100" value="${safe(item?.name || "")}"></label><label>Category<input name="category" required minlength="2" maxlength="60" value="${safe(item?.category || "")}" placeholder="Breakfast, Lunch, Dinner"></label></div>
    <label>Description<textarea name="description" required minlength="5" maxlength="500">${safe(item?.description || "")}</textarea></label>
    <div class="admin-form-row"><label>Price (₹)<input name="price" type="number" min="0" max="100000" step="0.01" required value="${item?.price ?? ""}"></label><label>Portion<input name="portion" required maxlength="50" value="${safe(item?.portion || "")}" placeholder="300 g"></label></div>
    <label>Preparation time (minutes)<input name="prep" type="number" min="1" max="240" required value="${item?.prep ?? 15}"></label>
    <h4>Nutrition per serving · estimates</h4>
    <div class="admin-form-row">${nutritionFields.map(([key, label, unit]) => `<label>${label} (${unit})<input name="nutrition_${key}" type="number" min="0" step="0.1" required value="${item?.nutrition?.[key] ?? ""}"></label>`).join("")}</div>
    <label>Ingredients, separated by commas<input name="ingredients" required value="${safe((item?.ingredients || []).join(", "))}"></label>
    <div class="admin-form-row"><label>Allergens, separated by commas<input name="allergens" value="${safe((item?.allergens || []).join(", "))}" placeholder="Milk, Sesame"></label><label>Dietary tags, separated by commas<input name="dietary" value="${safe((item?.dietary || []).join(", "))}" placeholder="Vegetarian, High protein"></label></div>
    <label>Recipe quantities per serving<textarea name="recipe" required placeholder="Paneer: 0.13&#10;Basmati rice: 0.10">${safe(recipe)}</textarea><small class="fine-print">One inventory ingredient per line as “ingredient: amount”. Use the inventory unit (kg, litres, or pieces); amounts must be positive.</small></label>
    <label>Optional ingredients, separated by commas<input name="optional_ingredients" value="${safe((item?.optional_ingredients || []).join(", "))}"></label>
    <label>Dish photo (JPEG, PNG, or WebP; up to 2 MB)<input id="dish-image-file" type="file" accept="image/jpeg,image/png,image/webp"></label>
    <div class="menu-image-preview" id="menu-image-preview">${preview ? `<img src="${safe(preview)}" alt="Current photo for ${safe(item?.name || "new dish")}">` : `<span>${safe(fallback)}</span>`}</div>
    <input type="hidden" name="image" value="${safe(item?.image || "🍽️")}">
    <button type="submit" class="button button-dark">${item ? "Save dish changes" : "Add to menu"}</button>
  </form>`;

  const form = $("#dish-form");
  const fileInput = $("#dish-image-file");
  const imagePreview = $("#menu-image-preview");
  let previewUrl = "";
  fileInput.addEventListener("change", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const file = fileInput.files[0];
    if (!file) return;
    previewUrl = URL.createObjectURL(file);
    imagePreview.innerHTML = `<img src="${previewUrl}" alt="Selected dish photo preview">`;
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form).entries());
    const ingredients = data.ingredients.split(",").map((part) => part.trim()).filter(Boolean);
    const splitList = (value) => value.split(",").map((part) => part.trim()).filter(Boolean);
    const recipeLines = data.recipe.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    const parsedRecipe = [];
    for (const line of recipeLines) {
      const separator = line.lastIndexOf(":");
      const ingredient = line.slice(0, separator).trim();
      const amount = Number(line.slice(separator + 1).trim());
      if (separator < 1 || !ingredient || !Number.isFinite(amount) || amount <= 0) {
        toast(`Check the recipe line “${line}”. Use ingredient: positive amount.`, "error");
        return;
      }
      parsedRecipe.push([ingredient, amount]);
    }
    if (!ingredients.length || !parsedRecipe.length) {
      toast("Add at least one ingredient and one recipe quantity.", "error");
      return;
    }
    const submit = $("button[type=submit]", form);
    submit.disabled = true;
    try {
      let image = data.image || "🍽️";
      const selectedFile = fileInput.files[0];
      if (selectedFile) {
        if (selectedFile.size > 2 * 1024 * 1024) throw new Error("Menu images must be 2 MB or smaller.");
        const upload = new FormData();
        upload.append("file", selectedFile);
        ({ url: image } = await api("/api/admin/menu-image", { method: "POST", body: upload }));
      }
      const payload = {
        name: data.name, category: data.category, description: data.description, price: Number(data.price),
        portion: data.portion, prep: Number(data.prep), image, available: true, recipe: parsedRecipe,
        optional_ingredients: splitList(data.optional_ingredients),
        nutrition: Object.fromEntries(nutritionFields.map(([key]) => [key, Number(data[`nutrition_${key}`])])),
        ingredients, allergens: splitList(data.allergens), dietary: splitList(data.dietary),
      };
      const endpoint = item ? `/api/admin/menu/${item.id}` : "/api/admin/menu";
      await api(endpoint, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
      toast(item ? "Dish updated." : "Dish added to the menu.");
      updateMenu();
      loadAdminDashboard();
    } catch (error) {
      toast(error.message, "error");
      submit.disabled = false;
    }
  });
}

function showExpenseForm() {
  $("#admin-action-result").innerHTML = `<form class="modal-form" id="expense-form"><div class="admin-form-row"><label>Category<input name="category" required placeholder="Supplies"></label><label>Amount (₹)<input name="amount" type="number" min="1" required></label></div><label>Description<input name="description" required></label><label>Date<input name="spent_on" type="date" value="${today()}" required></label><button class="button button-dark">Save expense</button></form>`;
  $("#expense-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try { await api("/api/admin/expenses", { method: "POST", body: JSON.stringify({ ...data, amount: Number(data.amount) }) }); toast("Expense recorded."); loadAdminDashboard(); }
    catch (error) { toast(error.message, "error"); }
  });
}

async function showDailyClose() {
  try {
    const report = await api(`/api/admin/daily-close?day=${today()}`);
    $("#admin-action-result").innerHTML = `<div class="admin-grid">${Object.entries({"Orders":report.order_count,"Revenue":money(report.revenue),"Discounts":money(report.discounts),"Cancelled":money(report.cancelled_value),"Expenses":money(report.recorded_expenses),"Est. surplus":money(report.estimated_operating_surplus)}).map(([label,value]) => `<div class="stat-card"><strong>${safe(value)}</strong><small>${label}</small></div>`).join("")}</div><p>${safe(report.note)}</p>`;
  } catch (error) { toast(error.message, "error"); }
}

function fillPlannerSelect() {
  $("#planner-dish").innerHTML = state.menu.map((item) => `<option value="${item.id}">${safe(item.name)} · ${item.nutrition.calories} kcal*</option>`).join("");
}

async function loadMealPlan() {
  if (!state.user) return;
  const requested = $("#plan-week").value || today();
  try {
    const data = await api(`/api/meal-plan?week=${requested}`);
    state.mealPlan = data.meals;
    renderMealPlan(data.week_start);
  } catch (error) { toast(error.message, "error"); }
}

function renderMealPlan(weekStart) {
  const start = weekStart || $("#plan-week").value || today();
  const monday = new Date(`${start}T12:00:00`);
  monday.setDate(monday.getDate() - monday.getDay() + (monday.getDay() === 0 ? -6 : 1));
  const days = Array.from({ length: 7 }, (_, index) => {
    const date = new Date(monday);
    date.setDate(monday.getDate() + index);
    return date.toISOString().slice(0, 10);
  });
  $("#planner-board").innerHTML = `<div class="week-grid">${days.map((day) => {
    const entries = state.mealPlan.filter((meal) => meal.plan_date === day);
    return `<div class="week-day"><strong>${new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric" })}</strong>${entries.map((meal) => `<div class="plan-entry">${safe(meal.name)}<small>${safe(meal.meal_type)} · ${meal.nutrition.calories * meal.quantity} kcal*</small><button class="remove-plan" data-remove-plan="${meal.id}" aria-label="Remove meal">×</button></div>`).join("")}</div>`;
  }).join("")}</div>`;
  const totals = state.mealPlan.reduce((sum, meal) => {
    sum.calories += meal.nutrition.calories * meal.quantity;
    sum.protein += meal.nutrition.protein * meal.quantity;
    sum.fibre += meal.nutrition.fibre * meal.quantity;
    return sum;
  }, { calories: 0, protein: 0, fibre: 0 });
  $("#daily-totals").innerHTML = state.mealPlan.length ? `<span class="daily-total"><strong>${totals.calories}</strong> kcal planned*</span><span class="daily-total"><strong>${totals.protein}</strong> g protein*</span><span class="daily-total"><strong>${totals.fibre}</strong> g fibre*</span>` : "";
  $$("[data-remove-plan]").forEach((button) => button.addEventListener("click", async () => {
    try { await api(`/api/meal-plan/${button.dataset.removePlan}`, { method: "DELETE" }); loadMealPlan(); }
    catch (error) { toast(error.message, "error"); }
  }));
}

async function loadTables() {
  const date = $("#booking-date").value;
  if (!date) return;
  const time = $("#booking-time").value;
  try {
    const data = await api(`/api/tables?date=${date}&time=${time}`);
    $("#table-list").innerHTML = data.tables.map((table) => `<button class="table-choice ${state.selectedTable === table.id ? "selected" : ""}" data-table="${table.id}" ${!table.available || table.seats < Number($("#booking-guests").value) ? "disabled" : ""}>${safe(table.label)}<span>${safe(table.zone)} · ${table.seats} seats${table.available ? "" : " · booked"}</span></button>`).join("");
    $$("[data-table]").forEach((button) => button.addEventListener("click", () => selectTable(Number(button.dataset.table))));
    updateSceneTables(data.tables);
  } catch (error) { $("#table-list").textContent = error.message; }
}

function selectTable(id) {
  state.selectedTable = id;
  $$(".table-choice").forEach((button) => button.classList.toggle("selected", Number(button.dataset.table) === id));
  if (state.three) state.three.highlightTable(id);
}

function openBookingForm() {
  if (!state.selectedTable) {
    toast("Choose an available table first.", "error");
    return;
  }
  const table = $(`[data-table="${state.selectedTable}"]`);
  const startsAt = `${$("#booking-date").value}T${$("#booking-time").value}:00`;
  openModal(`<span class="section-kicker">JUST ONE MORE THING</span><h2 id="modal-title">Let’s save your seat.</h2><p>Table ${safe(table?.textContent.split(" ")[0] || "")} · ${$("#booking-guests").value} guests · ${safe(startsAt.replace("T", " "))}</p>
    <form class="modal-form" id="booking-form"><label>Your name<input name="name" required minlength="2" maxlength="100" value="${safe(state.user?.full_name || "")}"></label><label>Email<input name="email" type="email" required maxlength="254" value="${safe(state.user?.email || "")}"></label><label>Phone<input name="phone" type="tel" required minlength="7" maxlength="30" placeholder="+91 98765 43210"></label><label>Anything we should know? (optional)<textarea name="requests" maxlength="500" placeholder="A high chair, a birthday, your favorite corner…"></textarea></label><button class="button button-dark button-full">Confirm reservation <span>↗</span></button></form>`);
  $("#booking-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const booking = await api("/api/reservations", { method: "POST", body: JSON.stringify({ ...values, table_id: state.selectedTable, guests: Number($("#booking-guests").value), starts_at: startsAt }) });
      openModal(`<span class="section-kicker">YOUR TABLE IS WAITING</span><h2 id="modal-title">It’s a date.</h2><p>All set for ${safe(booking.starts_at.replace("T", " "))} at table ${safe(booking.table)}.</p><div class="stat-card"><strong>${safe(booking.reference)}</strong><small>Your reservation reference</small></div><p>We look forward to welcoming you. Need to make a change? Contact our team.</p><button class="button button-dark button-full" id="booking-done">Lovely, thank you <span>✓</span></button>`);
      $("#booking-done").addEventListener("click", closeModal);
      loadTables();
    } catch (error) { toast(error.message, "error"); }
  });
}

async function placeOrder() {
  if (!state.user) {
    closeCart();
    openAuth("login");
    toast("Sign in to place your order.", "error");
    return;
  }
  const mode = $("#order-mode").value;
  const tableName = $("#dine-table")?.value;
  const table = mode === "dine-in" ? state.tableRecords?.find((entry) => entry.label.toLowerCase() === tableName?.trim().toLowerCase()) : null;
  if (mode === "dine-in" && !table) { toast("Enter a valid available table label (for example A1).", "error"); return; }
  try {
    const order = await api("/api/orders", { method: "POST", body: JSON.stringify({
      items: state.cart.map((line) => ({ menu_item_id: line.id, quantity: line.quantity, instructions: line.instructions })),
      mode, address: mode === "delivery" ? $("#delivery-address").value : "", table_id: table?.id || null, coupon: $("#coupon-code").value,
    }) });
    state.cart = [];
    saveCart();
    closeCart();
    openModal(`<span class="section-kicker">THANK YOU FOR GATHERING WITH US</span><h2 id="modal-title">We’ve got your order.</h2><p>Order ${safe(order.reference)} is ${safe(order.status)}. Our kitchen estimates about ${order.estimated_minutes} minutes — just a guide, not a guarantee.</p><div class="admin-grid"><div class="stat-card"><strong>${money(order.subtotal)}</strong><small>Subtotal</small></div><div class="stat-card"><strong>${money(order.tax)}</strong><small>Tax estimate</small></div><div class="stat-card"><strong>${money(order.total)}</strong><small>Total due</small></div><div class="stat-card"><strong>${order.estimated_minutes} min</strong><small>Wait estimate</small></div></div><p>Online payment isn’t enabled. Please pay at the restaurant or on delivery.</p><button class="button button-dark button-full" id="order-done">Sounds good <span>✓</span></button>`);
    $("#order-done").addEventListener("click", closeModal);
  } catch (error) { toast(error.message, "error"); }
}

function closeCart() {
  $("#cart-drawer").classList.remove("open");
  $("#cart-drawer").setAttribute("aria-hidden", "true");
}

const THREE_SOURCES = [
  "https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.min.js",
  "/assets/vendor/three.module.min.js",
  "https://unpkg.com/three@0.169.0/build/three.module.min.js",
  "https://esm.sh/three@0.169.0"
];
async function importThree() {
  const errors = [];
  for (const src of THREE_SOURCES) {
    try {
      return await Promise.race([import(src), new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), 8000))]);
    } catch (e) { errors.push((src.split("/")[2] || "local") + " (" + (e && e.message ? e.message.slice(0, 40) : "failed") + ")"); console.warn("[three] failed:", src, e); }
  }
  throw new Error("Three.js could not be loaded from: " + errors.join(", "));
}

async function initializeThree() {
  const containers = [$("#hero-scene"), $("#interior-scene")];
  try {
    const THREE = await importThree();
    const tablesData = await api(`/api/tables?date=${today()}&time=19:00`);
    state.tableRecords = tablesData.tables;
    containers.forEach((container, index) => {
      if (!container) return;
      const width = container.clientWidth || 640;
      const height = container.clientHeight || 450;
      const scene = new THREE.Scene();
      scene.background = new THREE.Color(index ? 0x78816d : 0x65745f);
      scene.fog = new THREE.Fog(0x596956, 7, 18);
      const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 60);
      camera.position.set(0, 5.3, index ? 9.8 : 10.8);
      camera.lookAt(0, 0.7, 0);
      const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      renderer.setSize(width, height);
      renderer.shadowMap.enabled = true;
      renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.15;
      container.prepend(renderer.domElement);
      scene.add(new THREE.HemisphereLight(0xffedce, 0x4c5a45, 2.1));
      const keyLight = new THREE.DirectionalLight(0xffd49a, 3.2);
      keyLight.position.set(-4, 8, 4);
      keyLight.castShadow = true;
      scene.add(keyLight);
      for (const [x, z] of [[-3, -2], [3, -2], [-3, 2], [3, 2]]) {
        const lamp = new THREE.PointLight(0xffc477, 18, 8);
        lamp.position.set(x, 3.6, z);
        scene.add(lamp);
        const glow = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffd294 }));
        glow.position.copy(lamp.position);
        scene.add(glow);
      }
      const floor = new THREE.Mesh(new THREE.BoxGeometry(12, 0.25, 10), new THREE.MeshStandardMaterial({ color: 0x877e66, roughness: 0.82 }));
      floor.position.y = -0.15;
      floor.receiveShadow = true;
      scene.add(floor);
      const backWall = new THREE.Mesh(new THREE.BoxGeometry(12, 4.3, 0.22), new THREE.MeshStandardMaterial({ color: 0x435345, roughness: 0.9 }));
      backWall.position.set(0, 2, -4.8);
      backWall.receiveShadow = true;
      scene.add(backWall);
      for (let x = -4; x <= 4; x += 2) {
        const frame = new THREE.Mesh(new THREE.BoxGeometry(1.25, 1.55, 0.08), new THREE.MeshStandardMaterial({ color: 0xdda966, emissive: 0x34200b }));
        frame.position.set(x, 2.25, -4.65);
        scene.add(frame);
      }
      const sign = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.44, 0.12), new THREE.MeshStandardMaterial({ color: 0xd7d0b4, emissive: 0x52432a }));
      sign.position.set(0, 3.73, -4.62);
      scene.add(sign);
      const signText = createLabel(THREE, "gather & grain", 0x314335);
      signText.position.set(0, 3.74, -4.52);
      scene.add(signText);
      const tableMeshes = [];
      const positions = [[-3,-2],[-1,-2],[1,-2],[3,-2],[-3,1],[0,1],[3,1],[-1,3]];
      state.tableRecords.forEach((table, tableIndex) => {
        const [x,z] = positions[tableIndex % positions.length];
        const group = new THREE.Group();
        group.position.set(x, 0, z);
        const status = table.available ? 0x9cae84 : 0xb47a57;
        const top = new THREE.Mesh(new THREE.CylinderGeometry(0.57,0.57,0.12,32), new THREE.MeshStandardMaterial({color:status,roughness:0.36}));
        top.position.y = 0.87;
        top.castShadow = true;
        top.userData.tableId = table.id;
        group.add(top);
        const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.08,0.12,0.78,12), new THREE.MeshStandardMaterial({color:0x4b5143}));
        stem.position.y = 0.43;
        group.add(stem);
        const base = new THREE.Mesh(new THREE.CylinderGeometry(0.3,0.3,0.08,20), new THREE.MeshStandardMaterial({color:0x4b5143}));
        base.position.y = 0.05;
        group.add(base);
        for (const angle of [0, Math.PI/2, Math.PI, Math.PI*1.5]) {
          const chair = new THREE.Mesh(new THREE.BoxGeometry(0.34,0.48,0.34), new THREE.MeshStandardMaterial({color:0xc2a984,roughness:0.8}));
          chair.position.set(Math.sin(angle)*0.82,0.34,Math.cos(angle)*0.82);
          chair.castShadow=true;
          group.add(chair);
        }
        const plate = new THREE.Mesh(new THREE.CylinderGeometry(0.19,0.19,0.025,28),new THREE.MeshStandardMaterial({color:0xf2eee1,roughness:0.28}));
        plate.position.set(-0.15,0.95,0.02);
        group.add(plate);
        scene.add(group);
        tableMeshes.push({id:table.id,top});
        const label = createLabel(THREE, table.label, 0xf9eed2);
        label.position.set(x,1.52,z);
        scene.add(label);
      });
      for (const [x,z] of [[-5,-2],[5,-2],[-5,3],[5,3]]) {
        const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.32,0.24,0.4,16),new THREE.MeshStandardMaterial({color:0x9a6f53}));
        pot.position.set(x,0.17,z);
        scene.add(pot);
        const plant = new THREE.Mesh(new THREE.ConeGeometry(0.42,1.5,8),new THREE.MeshStandardMaterial({color:0x536d50}));
        plant.position.set(x,1,z);
        plant.castShadow=true;
        scene.add(plant);
      }
      const raycaster = new THREE.Raycaster();
      const pointer = new THREE.Vector2();
      let dragging=false, moved=false, previousX=0, previousY=0, downX=0, downY=0, rotation=0, distance=index ? 10 : 11, selected=null;
      renderer.domElement.addEventListener("pointerdown", (event) => {
        dragging=true;moved=false;previousX=event.clientX;previousY=event.clientY;downX=event.clientX;downY=event.clientY;
        renderer.domElement.setPointerCapture(event.pointerId);
      });
      renderer.domElement.addEventListener("pointermove", (event) => {
        if (!dragging) return;
        if (Math.abs(event.clientX-downX)+Math.abs(event.clientY-downY)>6) moved=true;
        rotation += (event.clientX-previousX)*0.004;
        camera.position.x = Math.sin(rotation)*distance;
        camera.position.z = Math.cos(rotation)*distance;
        camera.position.y = Math.max(3,Math.min(8,camera.position.y+(previousY-event.clientY)*0.012));
        camera.lookAt(0,0.7,0);
        previousX=event.clientX;previousY=event.clientY;
      });
      renderer.domElement.addEventListener("pointerup", (event) => {
        if (!dragging) return;
        dragging=false;
        if (moved) return;
        const bounds=renderer.domElement.getBoundingClientRect();
        pointer.x=((event.clientX-bounds.left)/bounds.width)*2-1;
        pointer.y=-((event.clientY-bounds.top)/bounds.height)*2+1;
        raycaster.setFromCamera(pointer,camera);
        const hit=raycaster.intersectObjects(tableMeshes.map((entry)=>entry.top))[0];
        if (hit?.object.userData.tableId) {
          const found=state.tableRecords.find((entry)=>entry.id===hit.object.userData.tableId);
          if (found?.available&&found.seats>=Number($("#booking-guests").value)) selectTable(found.id);
          else toast("That table is reserved or too small for your party.", "error");
        }
      });
      renderer.domElement.addEventListener("wheel",(event)=>{
        event.preventDefault();
        distance=Math.max(7,Math.min(14,distance+event.deltaY*0.008));
        camera.position.x=Math.sin(rotation)*distance;camera.position.z=Math.cos(rotation)*distance;camera.lookAt(0,0.7,0);
      },{passive:false});
      const animate=()=>{
        requestAnimationFrame(animate);
        if(!dragging&&index===0){rotation+=0.0007;camera.position.x=Math.sin(rotation)*distance;camera.position.z=Math.cos(rotation)*distance;camera.lookAt(0,0.7,0)}
        renderer.render(scene,camera);
      };
      animate();
      const observer=new ResizeObserver(()=>{
        const w=container.clientWidth,h=container.clientHeight;
        if(w&&h){camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h)}
      });
      observer.observe(container);
      container.querySelector(".scene-loader")?.remove();
      if(index===1) state.three={highlightTable:(id)=>{
        selected=id;
        tableMeshes.forEach(({id:tableId,top})=>{
          const available=state.tableRecords.find((entry)=>entry.id===tableId)?.available;
          top.material.color.set(tableId===selected?0xd4a15f:available?0x9cae84:0xb47a57);
        });
      }};
    });
  } catch (error) {
    containers.forEach((container) => {
      const loader = container?.querySelector(".scene-loader");
      if (loader) loader.innerHTML = `<span>✦</span><small>THE ROOM IS READY · ${safe(error.message.slice(0, 90))}</small>`;
    });
  }
}

function createLabel(THREE, text, color) {
  const canvas=document.createElement("canvas");
  canvas.width=512;canvas.height=96;
  const ctx=canvas.getContext("2d");
  ctx.font="600 42px Georgia";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillStyle=`#${color.toString(16).padStart(6,"0")}`;ctx.fillText(text,256,48);
  const texture=new THREE.CanvasTexture(canvas);
  const material=new THREE.SpriteMaterial({map:texture,transparent:true});
  const sprite=new THREE.Sprite(material);
  sprite.scale.set(1.8,0.34,1);
  return sprite;
}

function updateSceneTables(tables) {
  state.tableRecords = tables;
  if (state.three) state.three.highlightTable(state.selectedTable);
}

function bindEvents() {
  $("#mobile-menu").addEventListener("click", () => $("#main-nav").classList.toggle("open"));
  $$("#main-nav a").forEach((link) => link.addEventListener("click", () => $("#main-nav").classList.remove("open")));
  $("#account-button").addEventListener("click", openAccount);
  $("#theme-toggle").addEventListener("click", () => {
    document.body.classList.toggle("theme-dark");
    localStorage.setItem("gg-theme", document.body.classList.contains("theme-dark") ? "dark" : "light");
  });
  if (localStorage.getItem("gg-theme") === "dark") document.body.classList.add("theme-dark");
  $("#cart-open").addEventListener("click", () => {
    renderCart();
    $("#cart-drawer").classList.add("open");
    $("#cart-drawer").setAttribute("aria-hidden", "false");
  });
  $("#cart-close").addEventListener("click", closeCart);
  $("#cart-drawer").addEventListener("click", async (event) => {
    const action = event.target.closest("[data-cart-action]");
    if (action) {
      const line = state.cart[Number(action.dataset.index)];
      if (action.dataset.cartAction === "plus") line.quantity = Math.min(20, line.quantity + 1);
      if (action.dataset.cartAction === "minus") line.quantity -= 1;
      if (action.dataset.cartAction === "remove" || line.quantity < 1) state.cart.splice(Number(action.dataset.index), 1);
      saveCart();
      return;
    }
    if (event.target.id === "place-order") { placeOrder(); return; }
  });
  $("#cart-drawer").addEventListener("change", (event) => {
    if (event.target.id !== "order-mode") return;
    $("#delivery-address-label").hidden = event.target.value !== "delivery";
    $("#dine-table-label").hidden = event.target.value !== "dine-in";
  });
  $("#menu-search").addEventListener("input", (event) => { state.query = event.target.value; updateMenu(); });
  $("#sort-menu").addEventListener("change", (event) => { state.sort = event.target.value; updateMenu(); });
  $("#diet-filters").addEventListener("click", (event) => {
    const button = event.target.closest("[data-diet]");
    if (!button) return;
    state.activeDiet = button.dataset.diet;
    $$(".filter-chip", $("#diet-filters")).forEach((chip) => chip.classList.toggle("active", chip === button));
    updateMenu();
  });
  $("#meal-filters").addEventListener("click", (event) => {
    const button = event.target.closest("[data-category]");
    if (!button) return;
    state.activeCategory = button.dataset.category;
    $$(".filter-chip", $("#meal-filters")).forEach((chip) => chip.classList.toggle("active", chip === button));
    updateMenu();
  });
  $("#avoid-toggle").addEventListener("click", () => {
    const panel = $("#allergen-panel");
    panel.hidden = !panel.hidden;
    $("#avoid-toggle").classList.toggle("active", !panel.hidden);
  });
  $("#allergen-panel").addEventListener("change", () => {
    state.avoid = [...$$("input:checked", $("#allergen-panel"))].map((input) => input.value);
    updateMenu();
  });
  $("#menu-grid").addEventListener("click", (event) => {
    const detail = event.target.closest("[data-detail]");
    const add = event.target.closest("[data-add]");
    const compare = event.target.closest("[data-compare]");
    if (detail) showDish(detail.dataset.detail);
    if (add) {
      const item = state.menu.find((entry) => entry.id === Number(add.dataset.add));
      if (item) addToCart(item);
    }
    if (compare) toggleCompare(Number(compare.dataset.compare));
  });
  $("#recommend-button").addEventListener("click", loadRecommendations);
  $("#goal-options").addEventListener("click", (event) => {
    const button = event.target.closest("[data-goal]");
    if (!button) return;
    state.goal = button.dataset.goal;
    $$(".goal-option", $("#goal-options")).forEach((option) => option.classList.toggle("active", option === button));
  });
  $("#recommend-results").addEventListener("click", (event) => {
    const add = event.target.closest("[data-add]");
    const item = state.menu.find((entry) => entry.id === Number(add?.dataset.add));
    if (item) addToCart(item);
  });
  $("#compare-select").addEventListener("click", (event) => {
    const button = event.target.closest("[data-compare]");
    if (button) toggleCompare(Number(button.dataset.compare));
  });
  $("#show-all-menu").addEventListener("click", () => {
    state.activeDiet = "";
    state.activeCategory = "";
    state.query = "";
    state.avoid = [];
    $("#menu-search").value = "";
    $("#allergen-panel").querySelectorAll("input").forEach((input) => input.checked = false);
    $$(".filter-chip", $("#meal-filters")).forEach((chip) => chip.classList.toggle("active", !chip.dataset.category));
    $$(".filter-chip", $("#diet-filters")).forEach((chip) => chip.classList.toggle("active", !chip.dataset.diet));
    updateMenu();
  });
  $("#booking-date").value = today();
  $("#booking-date").min = today();
  $("#booking-date").addEventListener("change", loadTables);
  $("#booking-time").addEventListener("change", loadTables);
  $("#booking-guests").addEventListener("change", loadTables);
  $("#refresh-tables").addEventListener("click", loadTables);
  $("#book-table").addEventListener("click", openBookingForm);
  $("#plan-week").value = today();
  $("#load-plan").addEventListener("click", () => {
    if (!state.user) openAuth("login");
    else loadMealPlan();
  });
  $("#add-to-plan").addEventListener("click", async () => {
    if (!state.user) { openAuth("login"); toast("Sign in to save your meal plan.", "error"); return; }
    try {
      await api("/api/meal-plan", { method: "POST", body: JSON.stringify({ plan_date: $("#plan-week").value || today(), meal_type: $("#planner-meal").value, menu_item_id: Number($("#planner-dish").value), quantity: 1 }) });
      toast("Added to your meal plan.");
      loadMealPlan();
    } catch (error) { toast(error.message, "error"); }
  });
  $("#modal-close").addEventListener("click", closeModal);
  $("#modal-backdrop").addEventListener("click", (event) => { if (event.target === $("#modal-backdrop")) closeModal(); });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") { closeModal(); closeCart(); } });
}

function toggleCompare(id) {
  if (state.compare.has(id)) state.compare.delete(id);
  else if (state.compare.size >= 3) toast("Choose up to three plates to compare.", "error");
  else state.compare.add(id);
  renderMenu();
  renderCompareOptions();
}

async function start() {
  bindEvents();
  initializeScrollDepth();
  renderCart();
  const health = await api("/api/health").catch(() => null);
  if (!health) {
    $("#menu-grid").innerHTML = '<div class="empty-state">The restaurant service is not running yet. Start it with <code>uvicorn main_code:app --reload</code>.</div>';
    return;
  }
  const userResult = await api("/api/auth/me");
  state.user = userResult.user;
  updateUserUI();
  updateMenu();
  loadTables();
  initializeThree();
}

start();
