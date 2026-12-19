import React from 'react';
import { ArrowRight, Check, ShoppingBag, Truck } from 'lucide-react';
import { Link, isRouteErrorResponse, useLoaderData, useLocation, useOutletContext, useRouteError } from 'react-router-dom';
import { AgentShopping } from './AgentShopping';
import { RecentOrders, RecentlyViewed } from './AccountHistory';
import { ShopProfile } from './ShopProfile';
import { Credits, Crumbs, FrameImage, StockStatus } from './CatalogPages';
import { frameName } from './api';
import { CheckoutSetup, deliveryWindow } from './CheckoutSetup';
import { AddressSummary, SavedDetails } from './SavedDetails';

export function SignIn({ title, message, returnTo, browserHint = false }) {
  const { search } = useLocation();
  return <div className="store-page">
    <Crumbs items={[[title]]} />
    <header className="page-heading"><h1>{title}</h1></header>
    <section className="empty-state">
      {new URLSearchParams(search).has('signin') && <p className="status error" role="alert">Google sign-in did not finish. Please try again.</p>}
      <p>{message}</p>
      <a className="primary" href={`/auth/google?return_to=${encodeURIComponent(returnTo)}`}>Continue with Google <ArrowRight size={17} /></a>
      {browserHint && <p>If Google sign-in fails in a preview, open this page in your regular browser and sign in with the Google account you connected to Lenskart.</p>}
    </section>
  </div>;
}

function LineItem({ item, children }) {
  return <article className="store-line">
    <Link className="cart-image frame-media" to={`/products/${item.sku}`}><FrameImage product={item} /></Link>
    <div className="store-line-description">
      <Link className="product-title" to={`/products/${item.sku}`}>{frameName(item)}</Link>
      <span className="match-note">SKU {item.sku}</span>
      {children || <span className="checkout-quantity">Qty {item.quantity}</span>}
    </div>
    <Credits value={item.subtotal_credits} />
  </article>;
}

export function BagPage() {
  const data = useLoaderData();
  const { user, cart, busy, changeCart } = useOutletContext();
  if (!user) return <SignIn title="Your bag" returnTo="/bag" message="Sign in to save frames in your bag and check out with app credits." />;
  const bag = cart || data;
  const hasStockIssue = bag?.items.some((item) => item.stock_issue);
  return <div className="store-page">
    <Crumbs items={[[ 'Your bag' ]]} />
    <header className="page-heading"><h1>Your bag</h1></header>
    {bag?.items.length ? <div className="purchase-layout">
      <section aria-label="Items in your bag" className="store-list">
        {bag.items.map((item) => <LineItem key={item.sku} item={item}>
          <StockStatus frame={item} />
          {item.stock_issue && <span className="match-note">Requested quantity unavailable</span>}
          <label className="quantity-control">Qty
            <select aria-label={`Quantity for SKU ${item.sku}`} value={item.quantity} disabled={busy || item.stock_status === 'out_of_stock'}
              onChange={(event) => changeCart(item, Number(event.target.value))}>
              {Array.from({ length: 10 }, (_, i) => <option key={i + 1}>{i + 1}</option>)}
            </select>
          </label>
          <button className="text-button" disabled={busy} onClick={() => changeCart(item, 0)}>Remove</button>
        </LineItem>)}
      </section>
      <aside className="purchase-summary">
        <h2>Order summary</h2>
        <p className="cart-total">Subtotal <Credits value={bag.total_credits} /></p>
        {hasStockIssue ? <p className="status error" role="alert">Adjust or remove unavailable quantities before checkout.</p>
          : <Link className="primary" to="/checkout">Checkout <ArrowRight size={17} /></Link>}
        <Link className="text-button" to="/shop">Continue shopping</Link>
      </aside>
    </div> : <section className="empty-state">
      <ShoppingBag size={27} aria-hidden="true" /><h2>Your bag is empty</h2>
      <Link className="primary" to="/shop">Explore frames <ArrowRight size={17} /></Link>
    </section>}
  </div>;
}

export function CheckoutPage() {
  const review = useLoaderData();
  const { user, busy, placeOrder, notify, cancelCheckout } = useOutletContext();
  if (!user) return <SignIn title="Checkout" returnTo="/checkout" message="Sign in to place your order with app credits." browserHint />;
  if (!review || review.empty) return <div className="store-page">
    <Crumbs items={[[ 'Your bag', '/bag' ], ['Checkout']]} />
    <header className="page-heading"><h1>Checkout</h1></header>
    <section className="empty-state"><h2>Your bag is empty</h2><Link className="primary" to="/shop">Explore frames</Link></section>
  </div>;

  if (review.stock_issues.length) return <div className="store-page">
    <Crumbs items={[[ 'Your bag', '/bag' ], ['Checkout']]} />
    <header className="page-heading"><h1>Check your bag</h1></header>
    <section className="empty-state">
      <p>Stock has changed. Adjust or remove these quantities before checkout.</p>
      <ul>{review.stock_issues.map((item) => <li key={item.sku}>SKU {item.sku} · Requested quantity unavailable</li>)}</ul>
      <Link className="primary" to="/bag">Back to bag <ArrowRight size={17} /></Link>
    </section>
  </div>;
  return <CheckoutSetup key={`${user.id}:${review.checkout_epoch}:${review.revision}:${review.quote?.checkout_id || ''}`}
    review={review} busy={busy} placeOrder={placeOrder} notify={notify} cancelCheckout={cancelCheckout} />;
}

function formattedDate(value) {
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' }).format(new Date(value));
}

export function ReceiptPage() {
  const order = useLoaderData();
  const { wallet } = useOutletContext();
  if (!order) return <SignIn title="Order details" returnTo="/account" message="Sign in to view orders in your account." />;
  return <div className="store-page">
    <Crumbs items={[[ 'Your account', '/account' ], ['Order details']]} />
    <header className="page-heading"><h1><Check className="receipt-check" aria-hidden="true" /> Order placed</h1>
      <p>{formattedDate(order.created_at)} · Order <code className="order-reference">{order.order_id}</code></p></header>
    <div className="purchase-layout">
      <div className="receipt-content">
        {order.shipping_address && <section className="checkout-panel receipt-delivery">
          <Truck size={22} aria-hidden="true" /><div>
            <h2>Estimated delivery</h2>
            <p><strong>{deliveryWindow(order.delivery_earliest, order.delivery_latest)}</strong></p>
            <AddressSummary address={order.shipping_address} />
          </div>
        </section>}
        <section aria-label="Ordered frames" className="store-list">{order.items.map((item) => <LineItem key={item.sku} item={item}>
          <span className="checkout-quantity">Qty {item.quantity}</span>
          {item.pairs.map((pair) => <span key={pair.pair_number} className="receipt-pair">
            {item.quantity > 1 && `Pair ${pair.pair_number} · `}{pair.lens_name} · {pair.wearer || 'No prescription'}
          </span>)}
        </LineItem>)}</section>
      </div>
      <aside className="purchase-summary">
        <h2>Payment summary</h2>
        <p className="cart-total">Paid <Credits value={order.total_credits} /></p>
        {wallet && <p className="cart-total">Current balance <Credits value={wallet.balance_credits} /></p>}
        <Link className="primary" to="/shop">Continue shopping <ArrowRight size={17} /></Link>
      </aside>
    </div>
  </div>;
}

export function AccountPage() {
  const data = useLoaderData();
  const { user, wallet, busy, accountAction, notify } = useOutletContext();
  if (!user) return <SignIn title="Your account" returnTo="/account"
    message="Sign in with Google to view your orders, use app credits, and manage your profile." />;
  return <div className="store-page">
    <Crumbs items={[[ 'Your account' ]]} />
    <header className="page-heading"><h1>Your account</h1></header>
    <div className="account-layout">
      <RecentlyViewed frames={data.profile?.recently_viewed ?? []} />
      <RecentOrders orders={data.orders} />
      <section className="account-section">
        <h2>{user.display_name}</h2><p>{user.email}</p>
        {wallet && <Credits value={wallet.balance_credits} />}
        <ShopProfile key={user.id} savedPhoto={data.profile?.photo_url} savedPortrait={data.profile?.portrait_url} savedPortraitAiReady={data.profile?.portrait_ai_ready} />
        {user.role === 'owner' && <p><Link className="secondary" to="/inventory">Manage inventory <ArrowRight size={16} /></Link></p>}
        <div className="account-actions">
          <Link className="text-button" to="/agent-shopping">Connect a shopping agent <ArrowRight size={16} /></Link>
          <button className="secondary" disabled={busy} onClick={() => accountAction('logout')}>Sign out</button>
        </div>
      </section>
      <SavedDetails key={user.id} notify={notify} />
    </div>
  </div>;
}

export function AgentsPage() {
  const { agentProps } = useOutletContext();
  return <div className="store-page agent-page">
    <Crumbs items={[[ 'Agent shopping' ]]} />
    <header className="page-heading"><h1>Agent shopping</h1></header>
    <AgentShopping {...agentProps} />
  </div>;
}

export function NotFoundPage() {
  return <div className="store-page"><Crumbs /><header className="page-heading"><h1>Page not found</h1>
    <Link className="primary" to="/shop">Browse frames <ArrowRight size={17} /></Link>
  </header></div>;
}

export function RouteError() {
  const error = useRouteError();
  if (error?.status === 404) return <NotFoundPage />;
  return <div className="store-page"><Crumbs /><header className="page-heading">
    <h1>Couldn’t load this page</h1>
    <p>{isRouteErrorResponse(error) ? error.statusText || error.data : error?.message || 'Please try again.'}</p>
    <Link className="secondary" to="/shop">Back to the catalog <ArrowRight size={17} /></Link>
  </header></div>;
}
