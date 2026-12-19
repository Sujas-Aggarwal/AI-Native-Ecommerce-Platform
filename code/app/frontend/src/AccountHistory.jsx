import React, { useEffect, useRef, useState } from 'react';
import { ArrowRight, ChevronLeft, ChevronRight, Glasses } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Credits } from './CatalogPages';
import { deliveryWindow } from './CheckoutSetup';
import { frameName } from './api';

const dateFormat = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium' });

function AccountFrame({ frame, decorative = false }) {
  const [failed, setFailed] = useState(false);
  const alt = decorative ? '' : frameName(frame);
  return <span className="account-frame frame-media">
    {frame.image_url && !failed
      ? <img src={frame.image_url} loading="lazy" decoding="async" alt={alt} onError={() => setFailed(true)} />
      : <Glasses size={25} role={alt ? 'img' : undefined} aria-label={alt || undefined} aria-hidden={!alt} />}
  </span>;
}

export function RecentlyViewed({ frames }) {
  const track = useRef(null);
  const [edges, setEdges] = useState({ start: true, end: true });

  function updateEdges() {
    const list = track.current;
    if (!list) return;
    const start = list.scrollLeft < 2;
    const end = list.scrollWidth - list.clientWidth - list.scrollLeft < 2;
    setEdges((previous) => previous.start === start && previous.end === end ? previous : { start, end });
  }

  useEffect(() => {
    const list = track.current;
    if (!list) return;
    const observer = new ResizeObserver(updateEdges);
    observer.observe(list);
    updateEdges();
    return () => observer.disconnect();
  }, [frames.length]);

  function scroll(direction) {
    const list = track.current;
    const [first, second] = list.children;
    if (second) list.scrollBy({ left: direction * (second.offsetLeft - first.offsetLeft) });
  }

  return <section className="account-section account-recent" aria-labelledby="account-recent-title">
    <div className="account-section-heading">
      <h2 id="account-recent-title">Recently viewed</h2>
      {frames.length > 1 && !(edges.start && edges.end) && <div className="account-carousel-controls">
        <button className="secondary" type="button" aria-label="Previous recently viewed frame"
          aria-controls="account-recent-track" disabled={edges.start} onClick={() => scroll(-1)}><ChevronLeft size={18} /></button>
        <button className="secondary" type="button" aria-label="Next recently viewed frame"
          aria-controls="account-recent-track" disabled={edges.end} onClick={() => scroll(1)}><ChevronRight size={18} /></button>
      </div>}
    </div>
    {frames.length ? <ul ref={track} id="account-recent-track" className="account-recent-track" onScroll={updateEdges}>
      {frames.map((frame) => <li key={frame.sku}>
        <Link className="account-recent-card" to={`/products/${frame.sku}`}>
          <AccountFrame key={frame.image_url} frame={frame} decorative />
          <span>{frameName(frame)}</span>
        </Link>
      </li>)}
    </ul> : <Link className="text-button" to="/shop">Browse frames <ArrowRight size={16} /></Link>}
  </section>;
}

export function RecentOrders({ orders }) {
  return <section className="account-section account-orders" aria-labelledby="account-orders-title">
    <h2 id="account-orders-title">Recent orders</h2>
    {orders.length ? <ul className="order-history">
      {orders.map((order) => {
        const hiddenItems = order.item_count - order.items.length;
        return <li key={order.order_id}>
          <Link className="order-preview" to={`/orders/${order.order_id}`}>
            <div className="order-preview-header">
              <div>
                <strong>Order {order.order_id.slice(0, 8)}</strong>
                <small>{dateFormat.format(new Date(order.created_at))}{order.pair_count > 0 && ` · ${order.pair_count} ${order.pair_count === 1 ? 'pair' : 'pairs'}`}</small>
              </div>
              <Credits value={order.total_credits} />
            </div>
            {order.items.length > 0 && <div className="order-preview-items">
              {order.items.map((frame) => <span className="order-preview-item" key={frame.sku} title={frameName(frame)}>
                <AccountFrame key={frame.image_url} frame={frame} />
              </span>)}
              {hiddenItems > 0 && <span className="order-preview-more">+{hiddenItems} more</span>}
            </div>}
            <div className="order-preview-footer">
              <small>{order.delivery_earliest
                ? `Estimated delivery ${deliveryWindow(order.delivery_earliest, order.delivery_latest)}`
                : 'No delivery estimate for this order'}</small>
              <span>View order <ArrowRight size={15} aria-hidden="true" /></span>
            </div>
          </Link>
        </li>;
      })}
    </ul> : <p>You haven’t placed any orders.</p>}
  </section>;
}
