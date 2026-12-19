import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, Link, Outlet, RouterProvider, useLoaderData, useLocation, useMatches,
  useNavigate, useNavigation, useNavigationType, useRevalidator } from 'react-router-dom';
import { Bot, ShoppingBag, UserRound, X } from 'lucide-react';
import { useWebMCP } from 'use-webmcp-tool';
import '@fontsource-variable/gantari/wght.css';
import '@fontsource-variable/playfair-display/wght.css';
import logo from '../../assets/Lenskart-Logo.png';
import { Toasts, useToasts } from './Toasts';
import { ShoppingAssistant } from './ShoppingAssistant';
import { TryOnPage } from './TryOnPage';
import { ShoppingReview } from './ShoppingReview';
import { InventoryPage } from './InventoryPage';
import { AccountPage, AgentsPage, BagPage, CheckoutPage, NotFoundPage, ReceiptPage, RouteError } from './AccountPages';
import { CatalogPage, ComparePage, Credits, HomePage, ProductPage, QuickPreview, RecommendationsPage, SimilarPage } from './CatalogPages';
import { frameName, invokeTool, request } from './api';
import { BASE_SEARCH, clearResultPages, comparePath, loadAccount, loadCatalog, loadComparison, loadProduct, loadRecommendations, loadSimilar, loadStore,
  privateLoader, recommendationsPath, resultPagePath, shopPath, similarPath, loadTryOn, tryOnPath } from './storeRoutes';
import { readTab, removeTab, writeTab } from './tabState';
import { armOrderChime } from './orderChime';
import { defaultAssistantMode, saveGuestAssistantMode } from './assistantPreference';
import './style.css';
import './storefront.css';

function WebTool({ definition, onRun, onStatus }) {
  const { supported, registered } = useWebMCP({
    ...definition,
    execute: (args, { signal }) => onRun(definition.name, args, { signal }),
  });
  useEffect(() => {
    onStatus(definition.name, { supported, registered });
    return () => onStatus(definition.name, undefined);
  }, [definition.name, onStatus, supported, registered]);
  return null;
}

function SiteHeader({ category, user, wallet, cart }) {
  return <header className="site-header">
    <div className="shell header-inner">
      <Link to="/" className="brand" aria-label="Lenskart home"><img src={logo} alt="Lenskart" /></Link>
      <nav aria-label="Shop categories" className="header-shop-nav">
        <Link to={shopPath({ category: 'eyeglasses' })} aria-current={category === 'eyeglasses' ? 'page' : undefined}>Eyeglasses</Link>
        <Link to={shopPath({ category: 'sunglasses' })} aria-current={category === 'sunglasses' ? 'page' : undefined}>Sunglasses</Link>
        <Link to="/shop" aria-current={category === 'all' ? 'page' : undefined}>All frames</Link>
      </nav>
      <div className="header-actions">
        <Link className="agent-button" to="/agent-shopping"><Bot size={18} aria-hidden="true" /> Agent shopping</Link>
        {user && wallet && <span className="header-wallet"><Credits value={wallet.balance_credits} /></span>}
        <Link className="icon-button" to="/account" aria-label={user ? 'Your account' : 'Sign in'}><UserRound size={21} /></Link>
        <Link className="icon-button bag-button" to="/bag" aria-label={`Shopping bag, ${cart?.quantity || 0} items`}>
          <ShoppingBag size={21} />{cart?.quantity > 0 && <span>{cart.quantity}</span>}
        </Link>
      </div>
    </div>
  </header>;
}

function SiteFooter() {
  return <footer className="site-footer">
    <div className="shell footer-inner">
      <Link to="/" className="brand" aria-label="Lenskart home"><img src={logo} alt="Lenskart" /></Link>
      <nav aria-label="Footer">
        <Link to="/shop">Shop frames</Link><Link to="/agent-shopping">Agent shopping</Link>
        <Link to="/account">Your account</Link><Link to="/bag">Your bag</Link>
      </nav>
    </div>
  </footer>;
}

const CHAT_RESULT_PAGES = new Set(['catalog', 'recommendations', 'similar']);

function Storefront() {
  const initial = useLoaderData();
  const { revalidate, state: revalidationState } = useRevalidator();
  const [user, setUser] = useState(initial.user);
  const [tools, setTools] = useState(initial.tools);
  const [cart, setCart] = useState(initial.cart);
  const [wallet, setWallet] = useState(initial.wallet);
  const [latestOrder, setLatestOrder] = useState(null);
  const [checkoutCancellation, setCheckoutCancellation] = useState(0);
  const [checkoutShortcuts, setCheckoutShortcuts] = useState(null);
  const [browserTools, setBrowserTools] = useState({});
  const [assistantMode, setAssistantMode] = useState(() => defaultAssistantMode(initial.user));
  const [assistantOpen, setAssistantOpen] = useState(() => readTab(
    `shop-assistant-open-${initial.user?.id || 'guest'}`, assistantMode === 'full',
  ));
  const workspace = assistantOpen && assistantMode === 'full';
  const [selected, setSelected] = useState([]);
  const [recentFrames, setRecentFrames] = useState(() => readTab(`shop-recent-frames-${initial.user?.id || 'guest'}`, []));
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [issue, setIssue] = useState('');
  const [mcpToken, setMcpToken] = useState(null);
  const { notify, dismiss, toasts, announcement } = useToasts();

  const navigate = useNavigate();
  const navigation = useNavigation();
  const location = useLocation();
  const navigationType = useNavigationType();
  const current = useMatches().at(-1);
  const page = current?.data;
  const routeId = current?.id;
  const filters = routeId === 'catalog' && page?.filters ? page.filters : null;
  const product = routeId === 'product' ? page : null;
  const anchor = routeId === 'similar' ? page?.anchor : null;
  const latestFilters = useRef(BASE_SEARCH);
  const navigationRevision = useRef(0);
  const handledLocation = useRef(location.key);
  const assistantDestination = useRef(null);
  const assistantPage = useRef({});
  const contactReview = useRef(null);
  const checkoutControls = useRef(null);
  const preferenceWrite = useRef(Promise.resolve());
  const recentScroll = useRef(new Map());
  const pointerFrame = useRef(null);

  useEffect(() => {
    let timer;
    let hovered = null;
    function pointerOver(event) {
      if (event.pointerType === 'touch') return;
      const frame = event.target.closest?.('[data-frame-sku]');
      if (frame === hovered) return;
      hovered = frame;
      clearTimeout(timer);
      pointerFrame.current = null;
      if (frame) {
        timer = setTimeout(() => {
          pointerFrame.current = Number(frame.dataset.frameSku);
        }, 400);
      }
    }
    function pointerOut(event) {
      if (!hovered || hovered.contains(event.relatedTarget instanceof Node ? event.relatedTarget : null)) return;
      hovered = null;
      pointerFrame.current = null;
      clearTimeout(timer);
    }
    document.addEventListener('pointerover', pointerOver);
    document.addEventListener('pointerout', pointerOut);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('pointerover', pointerOver);
      document.removeEventListener('pointerout', pointerOut);
    };
  }, []);
  const scrollKey = useRef(location.key);

  useLayoutEffect(() => {
    const destination = navigation.location || location;
    if (handledLocation.current === destination.key) return;
    handledLocation.current = destination.key;
    const path = destination.pathname + destination.search;
    if (assistantDestination.current !== path) navigationRevision.current += 1;
    assistantDestination.current = null;
    pointerFrame.current = null;
    setPreview(null);
    setIssue('');
  }, [location, navigation.location]);

  useLayoutEffect(() => {
    scrollKey.current = location.key;
    if (!workspace) window.scrollTo({ top: navigationType === 'POP' ? recentScroll.current.get(location.key) || 0 : 0, behavior: 'instant' });
  }, [location.key, navigationType, workspace]);

  useEffect(() => {
    if (workspace) return;
    const saveScroll = () => {
      const positions = recentScroll.current;
      positions.set(scrollKey.current, window.scrollY);
      if (positions.size > 40) positions.delete(positions.keys().next().value);
    };
    window.addEventListener('scroll', saveScroll, { passive: true });
    return () => window.removeEventListener('scroll', saveScroll);
  }, [workspace]);

  useEffect(() => {
    const label = product ? frameName(product) : ({
      catalog: 'Shop eyewear', similar: 'Similar frames', recommendations: 'For you', compare: 'Compare frames',
      bag: 'Your bag', checkout: 'Checkout', receipt: 'Order details', account: 'Your account', agents: 'Agent shopping',
    }[routeId]);
    document.title = workspace ? 'Ask Lenskart' : label ? `${label} | Lenskart` : 'Lenskart — Frames for every point of view';
    if (routeId !== 'agents') {
      setMcpToken(null);
    }
  }, [product, routeId, workspace]);

  useEffect(() => {
    if (!product) return;
    setRecentFrames((frames) => [product, ...frames.filter(({ sku }) => sku !== product.sku)].slice(0, 8));
    if (user) request('/api/profile/views', { method: 'POST', body: { sku: product.sku } }).catch(() => {});
  }, [product, user]);
  useEffect(() => { writeTab(`shop-recent-frames-${user?.id || 'guest'}`, recentFrames); }, [user, recentFrames]);
  useEffect(() => { writeTab(`shop-assistant-open-${user?.id || 'guest'}`, assistantOpen); }, [user, assistantOpen]);
  useEffect(() => { if (routeId === 'bag' && page) setCart(page); }, [routeId, page]);
  useEffect(() => {
    if (routeId === 'checkout' && page?.cart) {
      setCart(page.cart);
      setWallet({ balance_credits: page.balance_credits });
    }
  }, [routeId, page]);

  useLayoutEffect(() => {
    if (filters) latestFilters.current = filters;
    const context = latestFilters.current;
    const visible = routeId === 'catalog' ? page?.listing.items : page?.items;
    const tryOnSkus = routeId === 'try-on' ? page?.selected ?? [] : [];
    const availabilityParam = new URLSearchParams(location.search).get('availability');
    const resultAvailability = ['all', 'in_stock', 'out_of_stock', 'restocking'].includes(availabilityParam)
      ? availabilityParam : routeId === 'recommendations' ? 'in_stock' : 'all';
    assistantPage.current = {
      view: routeId,
      query: context.query,
      availability: routeId === 'similar' || routeId === 'recommendations' ? resultAvailability : context.availability,
      category: product?.category || anchor?.category || context.category,
      max_credits: context.max_credits,
      active_sku: product?.sku ?? anchor?.sku ?? (tryOnSkus.length === 1 ? tryOnSkus[0] : null),
      address_draft_id: routeId === 'shopping-review' && page?.kind === 'address' && page.status === 'pending'
        ? page.action_id : null,
      checkout_page: routeId === 'checkout',
      compared_skus: (routeId === 'compare' && page?.items?.length ? page.items : selected).map(({ sku }) => sku),
      visible_skus: routeId === 'try-on' ? tryOnSkus : (visible || []).slice(0, 12).map(({ sku }) => sku),
      recent_skus: recentFrames.map(({ sku }) => sku),
    };
  }, [filters, routeId, product, anchor, page, selected, recentFrames, location.search]);

  const getAssistantPage = useCallback(() => ({
    context: {
      ...assistantPage.current,
      highlighted_sku: pointerFrame.current,
    },
    revision: navigationRevision.current,
  }), []);

  async function saveContactReview(kind, links, { openOnly, signal }) {
    const form = contactReview.current;
    if (openOnly && (routeId !== 'shopping-review' || page?.kind !== 'prescription')) return null;
    if (!openOnly && form && (!kind || kind === form.kind)) {
      if (navigation.state !== 'idle' || revalidationState !== 'idle') {
        return { message: 'Let the review page finish loading, then ask me to save again.' };
      }
      return { ...await form.save(), kind: form.kind };
    }
    if (!kind) return { message: 'Say “save the address” or “save the prescription”.' };
    if (!user) return { message: `Sign in to save your ${kind}.` };

    const revision = navigationRevision.current;
    const { actions } = await request('/api/shopping-actions', { signal });
    const matching = actions.filter((action) => action.kind === kind);
    const fromChat = matching.filter(({ action_id }) => links.includes(`/review/${action_id}`));
    const candidates = fromChat.length ? fromChat : matching;
    if (!candidates.length) {
      return openOnly ? null : { message: `Share the ${kind} details first so I can open the form for you.` };
    }
    if (candidates.length > 1) {
      return { message: `Open the ${kind} form you want to save from this conversation.` };
    }

    const id = candidates[0].action_id;
    const reviewPath = `/review/${id}`;
    const path = `/api/shopping-actions/${id}`;
    if (openOnly) {
      if (revision === navigationRevision.current) navigate(reviewPath, { replace: true });
      return { message: 'No prescription needed. I’ve opened the delivery address for you to review.' };
    }
    try {
      const action = await request(path, { signal });
      if (action.status === 'pending') {
        await request(`${path}/confirm`, { method: 'POST', body: action.draft, signal });
      } else if (action.status !== 'completed') {
        return { message: `This ${kind} form was cancelled.` };
      }
    } catch (error) {
      if (error.status !== 422) throw error;
      if (revision === navigationRevision.current) navigate(reviewPath);
      return { message: `The ${kind} still needs attention. ${error.message} Update the review form and ask me to save again.` };
    }
    notify(kind === 'address' ? 'Address saved' : 'Prescription saved');
    if (revision === navigationRevision.current) navigate('/account', { replace: true });
    return { status: 'saved', kind };
  }

  const applyResult = useCallback((name, args, result, { silent = false, assistant = false } = {}) => {
    let path;
    switch (name) {
      case 'search_products':
        path = shopPath({ ...args, mode: result.search_mode || args.mode });
        break;
      case 'try_on_frames':
        path = tryOnPath(args.skus);
        break;
      case 'recommend_for_you':
        path = recommendationsPath(args);
        break;
      case 'recommend_similar':
        path = similarPath(args.sku, args);
        break;
      case 'get_product_details':
        path = `/products/${result.sku}`;
        break;
      case 'compare_products':
        setSelected(result.items);
        path = comparePath(result.items.map(({ sku }) => sku));
        break;
      case 'get_cart':
      case 'set_cart_item':
      case 'set_cart_items':
        setCart(result);
        if (name === 'get_cart' && assistant && !args?.show_bag &&
          routeId === 'checkout') return;
        path = '/bag';
        break;
      case 'review_checkout':
      case 'get_checkout_options':
        if (result?.cart) {
          setCart(result.cart);
          setWallet({ balance_credits: result.balance_credits });
        }
        if (assistant && !user) return;
        if (!(result?.cart ?? cart)?.quantity && assistant && name === 'get_checkout_options') return;
        path = (result?.cart ?? cart)?.quantity ? '/checkout' : '/bag';
        break;
      case 'prepare_checkout':
        path = '/checkout';
        break;
      case 'cancel_checkout':
        setCheckoutCancellation((value) => value + 1);
        navigate('/bag', { replace: true });
        return;
      case 'draft_address':
      case 'draft_prescription':
        path = `/review/${result.action_id}`;
        break;
      case 'get_wallet':
        setWallet(result);
        path = '/account';
        break;
      default:
        return;
    }
    const destination = navigation.location || location;
    if (silent) return;
    if (['search_products', 'recommend_for_you', 'recommend_similar', 'compare_products'].includes(name)) {
      path = resultPagePath(path, result);
    }
    if (path === destination.pathname + destination.search) {
      if ((['draft_address', 'prepare_checkout'].includes(name) || args?.show_checkout) &&
        location.pathname === path && navigation.state === 'idle') revalidate();
      return;
    }
    const contact = name === 'draft_address' || name === 'draft_prescription';
    const returnTo = ['/checkout', '/bag'].includes(destination.pathname) ? destination.pathname
      : location.state?.returnTo;
    if (assistant) assistantDestination.current = path;
    navigate(path, { state: contact && returnTo ? { returnTo } : undefined });
  }, [navigate, location, navigation.location, navigation.state, page?.kind, routeId, setSelected, user, cart, revalidate]);

  const runAction = useCallback(async (name, args = {}, options = {}) => {
    const revision = ++navigationRevision.current;
    const before = name === 'set_cart_item' ? cart?.items.find(({ sku }) => sku === args.sku) : null;
    const result = await invokeTool(name, args, options);
    if (!options.signal?.aborted) {
      if (name === 'set_cart_item') {
        const current = result.items.find(({ sku }) => sku === args.sku);
        const frame = current || before || options.frame;
        const detail = frame ? frameName(frame) : `SKU ${args.sku}`;
        if (!current) {
          notify('Removed from your bag', { detail, informational: true });
        } else if (!before || before.quantity !== current.quantity) {
          notify(before ? 'Bag updated' : 'Added to your bag', {
            detail: before ? `${detail} · Qty ${current.quantity}` : detail,
            action: { to: '/bag', label: 'View bag' },
          });
        }
      }
      if (name === 'set_cart_items') {
        notify('Bag updated', {
          action: { to: '/bag', label: 'View bag' },
        });
      }
      if (revision === navigationRevision.current && options.isCurrent?.() !== false) {
        applyResult(name, args, result, options);
      }
      else if (name === 'set_cart_item' || name === 'set_cart_items') setCart(result);
    }
    return result;
  }, [applyResult, cart, notify]);

  // A streaming turn can outlive the page it started on. Consult the latest
  // navigation state before opening results, without remounting the assistant.
  const assistantApply = useRef(applyResult);
  useLayoutEffect(() => { assistantApply.current = applyResult; }, [applyResult]);
  const applyAssistantTool = useCallback(({ name, arguments: args, result, silent }, revision) => {
    if (navigationRevision.current === revision) assistantApply.current(name, args, result, { assistant: true, silent });
  }, []);

  const toggleComparison = useCallback((frame) => {
    const included = selected.some(({ sku }) => sku === frame.sku);
    if (!included && selected.length >= 4) return;
    setSelected((previous) => included ? previous.filter(({ sku }) => sku !== frame.sku) : [...previous, frame]);
    notify(included ? 'Removed from comparison' : 'Added to comparison', { detail: frameName(frame), informational: included });
  }, [notify, selected, setSelected]);

  const updateBrowserTool = useCallback((name, status) => {
    setBrowserTools((current) => {
      const next = { ...current };
      if (status) next[name] = status;
      else delete next[name];
      return next;
    });
  }, []);

  async function changeCart(frame, quantity) {
    if (!user) {
      navigate('/account');
      return;
    }
    setIssue('');
    setBusy(true);
    try {
      await runAction('set_cart_item', { sku: frame.sku, quantity }, { silent: true, frame });
    } catch (error) {
      setIssue(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function cancelCheckout() {
    setIssue('');
    try {
      return await runAction('cancel_checkout');
    } catch (failure) {
      setIssue(failure.message);
      throw failure;
    }
  }

  async function placeOrder(confirmation) {
    const sound = armOrderChime();
    const revision = ++navigationRevision.current;
    setIssue('');
    setBusy(true);
    try {
      const order = await request('/api/checkout', { method: 'POST', body: confirmation });
      removeTab(`shop-checkout-${user.id}`);
      const soundFinished = sound?.play().catch(() => {});
      setLatestOrder({ ...order, soundFinished });
      setCart(order.cart);
      setWallet({ balance_credits: order.balance_credits });
      notify('Order placed', { action: { to: `/orders/${order.order_id}`, label: 'View order' } });
      if (revision === navigationRevision.current) navigate(`/orders/${order.order_id}`, { replace: true });
      return order;
    } catch (error) {
      sound?.close();
      throw error;
    } finally {
      setBusy(false);
    }
  }

  async function accountAction(action) {
    setBusy(true);
    setIssue('');
    try {
      if (action === 'logout') {
        await request('/api/logout', { method: 'POST' });
        clearResultPages();
        for (const key of ['chat', 'draft', 'recent-frames', 'assistant-open', 'checkout', 'assistant-checkout']) removeTab(`shop-${key}-${user.id}`);
        setUser(null);
        setAssistantMode(defaultAssistantMode(null));
        setLatestOrder(null);
        setCart(null);
        setWallet(null);
        setRecentFrames([]);
        setMcpToken(null);
        setAssistantOpen(false);
        setTools((await request('/api/tools')).tools);
        notify('Signed out');
      } else if (action === 'create') {
        const result = await request('/api/mcp-token', { method: 'POST' });
        setMcpToken(result.token);
        notify('MCP access token created');
      } else {
        await request('/api/mcp-token', { method: 'DELETE' });
        setMcpToken(null);
        notify('MCP access revoked', { informational: true });
      }
    } catch (error) {
      setIssue(error.message);
    } finally {
      setBusy(false);
    }
  }

  const openAssistant = () => setAssistantOpen(true);
  function chooseAssistantMode(mode) {
    setAssistantMode(mode);
    if (routeId === 'checkout') revalidate();
    if (!user) {
      saveGuestAssistantMode(mode);
      return;
    }
    preferenceWrite.current = preferenceWrite.current.then(() =>
      request('/api/me/assistant-mode', { method: 'PATCH', body: { mode } })
    ).catch(() => notify('Couldn’t save your assistant mode', { informational: true }));
  }

  const inlineShopping = workspace && routeId !== 'home' && !CHAT_RESULT_PAGES.has(routeId);
  const inlineFrames = workspace && CHAT_RESULT_PAGES.has(routeId)
    ? (routeId === 'catalog' ? page?.listing?.items : page?.items)?.slice(0, 12)
    : undefined;

  const outlet = {
    user, cart, wallet, busy, notify, changeCart, placeOrder, accountAction, openAssistant, contactReview, checkoutControls, setCheckoutShortcuts, cancelCheckout,
    selected, toggleComparison, openPreview: setPreview, budget: latestFilters.current.max_credits,
    agentProps: { accountReady: true, user, tools, browserTools, token: mcpToken, busy, onAccountAction: accountAction },
  };

  return <>
    {tools.map((tool) => <WebTool key={tool.name} definition={tool} onRun={runAction} onStatus={updateBrowserTool} />)}
    {!workspace && <a className="skip-link" href="#store-content">Skip to content</a>}
    <div className={workspace ? 'assistant-workspace' : undefined}>
      {navigation.state === 'loading' && <div className="route-progress" role="status" aria-label="Loading page" />}
      {!workspace && <>
        <SiteHeader category={filters?.category} user={user} wallet={wallet} cart={cart} />
        <main id="store-content" className="shell">
          {issue && <p className="status error route-issue" role="alert">{issue} <button className="text-button" onClick={() => setIssue('')}>Dismiss</button></p>}
          <Outlet context={outlet} />
        </main>
        <SiteFooter />
        {selected.length > 0 && routeId === 'catalog' && <aside className="compare-bar" aria-label="Selected frames">
          <span>{selected.length} {selected.length === 1 ? 'frame' : 'frames'} selected</span>
          {selected.length >= 2 && <Link className="primary" to={comparePath(selected.map(({ sku }) => sku))}>Compare frames</Link>}
          <button className="icon-button" aria-label="Clear comparison" onClick={() => {
            setSelected([]);
            notify('Comparison cleared', { informational: true });
          }}><X size={18} /></button>
        </aside>}
      </>}
      <ShoppingAssistant key={user?.id || 'guest'} open={assistantOpen} user={user}
        latestOrder={latestOrder} checkoutCancellation={checkoutCancellation} cancelCheckout={cancelCheckout}
        onOpen={openAssistant} onClose={() => setAssistantOpen(false)}
        mode={assistantMode} onModeChange={chooseAssistantMode}
        onNewChat={() => { if (routeId !== 'home') navigate('/'); }}
        shoppingFrames={inlineFrames}
        shoppingPanelKey={inlineShopping ? location.key : undefined}
        shoppingPanel={inlineShopping ? <section className="assistant-inline-shopping" data-view={routeId} aria-label="Shopping details">
          {issue && <p className="status error" role="alert">{issue}</p>}
          <Outlet context={outlet} />
        </section> : null}
        getPage={getAssistantPage} applyTool={applyAssistantTool} runTool={runAction} saveContactReview={saveContactReview}
        openCheckout={() => { if (cart?.quantity && routeId !== 'checkout') navigate('/checkout'); }}
        selected={routeId === 'compare' ? page?.items ?? [] : selected}
        shortcutPage={{ view: routeId, frame: product, cart: routeId === 'checkout' && page?.empty ? null : cart,
          checkout: checkoutShortcuts, busy,
          contactKind: routeId === 'shopping-review' && page?.status === 'pending' ? page.kind : null,
          tryOnFrames: routeId === 'try-on' ? page?.result?.items : null,
        }}
        changeCart={changeCart} checkoutAction={(name) => checkoutControls.current?.[name]?.()}
        openAccount={() => navigate('/account')} />
    </div>
    <Toasts toasts={toasts} announcement={announcement} dismiss={dismiss} />
    {preview && <QuickPreview frame={preview} onClose={() => setPreview(null)} />}
  </>;
}

const router = createBrowserRouter([{
  path: '/', id: 'store', loader: loadStore, shouldRevalidate: () => false,
  element: <Storefront />, errorElement: <main className="shell"><RouteError /></main>,
  hydrateFallbackElement: <main className="shell"><p className="status" role="status">Loading Lenskart…</p></main>,
  children: [
    { index: true, id: 'home', element: <HomePage /> },
    { path: 'shop', id: 'catalog', loader: loadCatalog, element: <CatalogPage /> },
    { path: 'try-on', id: 'try-on', loader: loadTryOn, element: <TryOnPage /> },
    { path: 'for-you', id: 'recommendations', loader: loadRecommendations, element: <RecommendationsPage /> },
    { path: 'products/:sku', id: 'product', loader: loadProduct, element: <ProductPage /> },
    { path: 'products/:sku/similar', id: 'similar', loader: loadSimilar, element: <SimilarPage /> },
    { path: 'compare', id: 'compare', loader: loadComparison, element: <ComparePage /> },
    { path: 'bag', id: 'bag', loader: privateLoader('/api/cart'), element: <BagPage /> },
    { path: 'checkout', id: 'checkout', loader: privateLoader('/api/checkout'), element: <CheckoutPage /> },
    { path: 'orders/:orderId', id: 'receipt', loader: privateLoader(({ orderId }) => `/api/orders/${encodeURIComponent(orderId)}`), element: <ReceiptPage /> },
    { path: 'account', id: 'account', loader: loadAccount, element: <AccountPage /> },
    { path: 'inventory', element: <InventoryPage /> },
    { path: 'review/:actionId', id: 'shopping-review', loader: privateLoader(({ actionId }) => `/api/shopping-actions/${encodeURIComponent(actionId)}`), element: <ShoppingReview /> },
    { path: 'agent-shopping', id: 'agents', element: <AgentsPage /> },
    { path: '*', id: 'missing', element: <NotFoundPage /> },
  ].map((route) => ({ ...route, errorElement: <RouteError /> })),
}]);

createRoot(document.getElementById('root')).render(<RouterProvider router={router} />);
