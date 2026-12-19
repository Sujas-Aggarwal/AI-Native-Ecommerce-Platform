import React, { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Coins,
  Eye,
  Search,
  ShoppingBag,
  Sparkles,
  X,
} from "lucide-react";
import {
  Link,
  useLoaderData,
  useNavigate,
  useOutletContext,
} from "react-router-dom";
import { formatCredits, frameName, stockLabel } from "./api";
import {
  AVAILABILITY_OPTIONS,
  CATEGORIES,
  FRAME_FILTERS,
  comparePath,
  shopPath,
  similarPath,
  tryOnPath,
} from "./storeRoutes";

const EDITS = [
  {
    name: "The Statement Edit",
    headline: "A little more\n character.",
    copy: "Go for a bold shape, a vivid finish, or a frame with an unexpected detail.",
    sku: 1750,
    image: "/images/eyeglasses/854/product/mt7125_1.jpg",
    category: "eyeglasses",
    query: "Cat Eye",
    action: "Shop cat-eye frames",
    color: "blush",
  },
  {
    name: "The Aviator Edit",
    headline: "Made for days\n in the sun.",
    copy: "Classic aviators and everyday shades for wherever you’re headed.",
    sku: 2680,
    image: "/images/sunglasses/389/product/lusmt00782_1.jpg",
    category: "sunglasses",
    action: "Shop sunglasses",
    color: "sky",
  },
  {
    name: "Everyday Eyeglasses",
    headline: "A fresh frame\n for every day.",
    copy: "Find light, clean silhouettes that fit right into your routine.",
    sku: 1020,
    image: "/images/eyeglasses/410/product/mt6189_1.jpg",
    category: "eyeglasses",
    action: "Shop eyeglasses",
    color: "lilac",
  },
];

export function Credits({ value }) {
  return (
    <span className="credits">
      <Coins size={15} aria-hidden="true" /> {formatCredits(value)} credits
    </span>
  );
}

export function StockStatus({ frame }) {
  const label = stockLabel(frame);
  return (
    label && (
      <span
        className={`stock-status stock-${frame.stock_status || frame.availability}`}
      >
        {label}
      </span>
    )
  );
}

export function FrameImage({ product, src, ...props }) {
  return (
    <img src={src || product.image_url} alt={frameName(product)} {...props} />
  );
}

export function Crumbs({ items = [] }) {
  return (
    <nav aria-label="Breadcrumb" className="breadcrumbs">
      <Link to="/">Home</Link>
      {items.map(([name, to]) => (
        <React.Fragment key={name}>
          <ChevronRight size={13} aria-hidden="true" />
          {to ? (
            <Link to={to}>{name}</Link>
          ) : (
            <span aria-current="page">{name}</span>
          )}
        </React.Fragment>
      ))}
    </nav>
  );
}

export function HomePage() {
  const { openAssistant } = useOutletContext();
  const [slide, setSlide] = useState(0);
  const current = EDITS[slide];
  function step(by) {
    setSlide((index) => (index + by + EDITS.length) % EDITS.length);
  }

  return (
    <div className="shop-home">
      <section
        className={`home-hero home-hero-${current.color}`}
        aria-label="Featured eyewear"
      >
        <div className="home-hero-content" key={current.name}>
          <p className="home-eyebrow">{current.name}</p>
          <h1>{current.headline}</h1>
          <p className="home-hero-copy">{current.copy}</p>
          <Link className="primary home-hero-cta" to={shopPath(current)}>
            {current.action} <ArrowRight size={18} />
          </Link>
        </div>
        <Link
          className="home-hero-image"
          to={`/products/${current.sku}`}
          aria-label={`View featured frame in ${current.name}`}
        >
          <span className="home-hero-circle" aria-hidden="true" />
          <img src={current.image} alt="" fetchPriority="high" />
          <span className="home-hero-detail">
            View featured frame <ArrowRight size={16} />
          </span>
        </Link>
        <div className="home-carousel" aria-label="Featured range controls">
          <button
            type="button"
            aria-label="Previous featured range"
            onClick={() => step(-1)}
          >
            <ChevronLeft size={18} />
          </button>
          {EDITS.map((edit, i) => (
            <button
              type="button"
              className="home-dot"
              key={edit.name}
              aria-label={`Show ${edit.name}`}
              aria-pressed={i === slide}
              onClick={() => setSlide(i)}
            />
          ))}
          <button
            type="button"
            aria-label="Next featured range"
            onClick={() => step(1)}
          >
            <ChevronRight size={18} />
          </button>
        </div>
      </section>

      <section className="home-ranges" aria-labelledby="ranges-title">
        <div className="home-section-heading">
          <h2 id="ranges-title">Shop by range</h2>
          <Link className="text-button" to="/shop">
            Browse all frames <ArrowRight size={16} />
          </Link>
        </div>
        <div className="home-range-grid">
          {[
            {
              title: "Eyeglasses",
              description: "Everyday frames",
              image: EDITS[1].image,
              category: "eyeglasses",
              color: "lilac",
            },
            {
              title: "Sunglasses",
              description: "From aviators to oversized shades",
              image: "/images/sunglasses/105/product/spl7056_1.jpg",
              category: "sunglasses",
              color: "sky",
            },
            {
              title: "Statement Frames",
              description: "Angular and geometric designs",
              image: "/images/eyeglasses/1087/product/mt7634_1.jpg",
              category: "eyeglasses",
              query: "Geometric",
              color: "blush",
            },
          ].map((range) => (
            <Link
              className={`home-range range-${range.color}`}
              key={range.title}
              to={shopPath(range)}
            >
              <div className="home-range-image">
                <img src={range.image} alt="" loading="lazy" />
              </div>
              <div className="home-range-info">
                <div>
                  <h3>{range.title}</h3>
                  <p>{range.description}</p>
                </div>
                <ArrowRight size={20} />
              </div>
            </Link>
          ))}
        </div>
      </section>
      <section className="home-styles" aria-labelledby="style-title">
        <div>
          <h2 id="style-title">Find your frame shape</h2>
          <div className="shape-links">
            {["Aviator", "Round", "Rectangle", "Cat Eye"].map((shape) => (
              <Link key={shape} to={shopPath({ query: shape })}>
                {shape} <ArrowRight size={15} />
              </Link>
            ))}
          </div>
        </div>
        <div className="home-style-help">
          <Sparkles size={21} aria-hidden="true" />
          <h3>Need help choosing?</h3>
          <p>Tell Ask Lenskart what you like and compare a few options.</p>
          <button className="text-button" onClick={openAssistant}>
            Ask Lenskart <ArrowRight size={16} />
          </button>
        </div>
      </section>
    </div>
  );
}

export function CatalogPage() {
  const { filters, listing } = useLoaderData();
  const { selected, toggleComparison, openPreview } = useOutletContext();
  const [draft, setDraft] = useState(filters.query);
  const navigate = useNavigate();
  useEffect(() => setDraft(filters.query), [filters.query]);
  function search(changes) {
    navigate(shopPath({ ...filters, offset: 0, ...changes }));
  }

  const title = filters.query
    ? `Results for “${filters.query}”`
    : CATEGORIES.find(([value]) => value === filters.category)[1];

  return (
    <div className="store-page catalog-page">
      <Crumbs items={[[title]]} />
      <div className="collection-heading">
        <div>
          <h1>{title}</h1>
          <p>Explore the catalog by style, color, and price.</p>
        </div>
        <form
          className="search-box"
          role="search"
          onSubmit={(event) => {
            event.preventDefault();
            search({ query: draft, mode: "keyword" });
          }}
        >
          <Search size={19} aria-hidden="true" />
          <input
            type="search"
            aria-label="Search frames"
            placeholder="Search style, color, or SKU"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            maxLength={100}
          />
          <button
            aria-label="Search by description"
            title="Search by description"
            type="button"
            disabled={!draft.trim()}
            onClick={() => search({ query: draft, mode: "semantic" })}
          >
            <Sparkles size={17} />
          </button>
          <button aria-label="Search" type="submit">
            <ArrowRight size={19} />
          </button>
        </form>
      </div>
      <div className="filters">
        <nav className="category-filters" aria-label="Filter by category">
          {CATEGORIES.map(([value, label]) => (
            <Link
              key={value}
              className={
                filters.category === value ? "filter active" : "filter"
              }
              aria-current={filters.category === value ? "page" : undefined}
              to={shopPath({ ...filters, category: value, offset: 0 })}
            >
              {label}
            </Link>
          ))}
        </nav>
        <label className="sort">
          Availability
          <select
            value={filters.availability}
            onChange={(event) => search({ availability: event.target.value })}
          >
            {AVAILABILITY_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="sort">
          Sort by
          <select
            value={filters.sort}
            onChange={(event) => search({ sort: event.target.value })}
          >
            <option value="featured">Featured</option>
            <option value="price_asc">Price: low to high</option>
            <option value="price_desc">Price: high to low</option>
          </select>
        </label>
      </div>
      {Object.keys(FRAME_FILTERS)
        .filter((field) => filters[field])
        .map((field) => (
          <p
            className="active-budget"
            key={field}
            style={{ marginInlineEnd: 6 }}
          >
            {filters[field]}
            <button
              className="text-button"
              onClick={() => search({ [field]: null })}
              aria-label={`Clear ${field.replace("frame_", "")} filter`}
            >
              <X size={15} />
            </button>
          </p>
        ))}
      {filters.max_credits != null && (
        <p className="active-budget">
          Up to {formatCredits(filters.max_credits)} credits
          <button
            className="text-button"
            onClick={() => search({ max_credits: null })}
            aria-label="Clear price limit"
          >
            <X size={15} />
          </button>
        </p>
      )}
      {filters.mode === "semantic" &&
        listing.search_mode !== "semantic" &&
        listing.items.length > 0 && (
          <p className="status">Showing keyword matches for this search.</p>
        )}
      {listing.items.length ? (
        <div className="product-grid">
          {listing.items.map((item) => {
            const inComparison = selected.some(({ sku }) => sku === item.sku);
            return (
              <article
                className="product-card"
                key={item.sku}
                data-frame-sku={item.sku}
              >
                <div className="catalog-image-area">
                  <Link
                    className="product-image frame-media"
                    to={`/products/${item.sku}`}
                  >
                    <FrameImage product={item} loading="lazy" />
                  </Link>
                  <button
                    className="quick-view"
                    type="button"
                    aria-label={`Quick view: ${frameName(item)}`}
                    onClick={() => openPreview(item)}
                  >
                    <Eye size={17} aria-hidden="true" /> <span>Quick view</span>
                  </button>
                </div>
                <div className="product-info">
                  <span className="product-category">{item.category}</span>
                  <Link className="product-title" to={`/products/${item.sku}`}>
                    {frameName(item)}
                  </Link>
                  <Credits value={item.price_credits} />
                  <StockStatus frame={item} />
                  <button
                    className="compare-toggle"
                    aria-pressed={inComparison}
                    disabled={!inComparison && selected.length >= 4}
                    onClick={() => toggleComparison(item)}
                  >
                    {inComparison && <Check size={14} />}
                    {inComparison ? "Selected" : "Compare"}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        <div className="empty-state">
          <h2>No frames found</h2>
          <p>Try another search or clear the current filters.</p>
          <Link className="secondary" to="/shop">
            Clear filters
          </Link>
        </div>
      )}
      {(filters.offset > 0 || listing.next_offset != null) && (
        <nav className="catalog-pagination" aria-label="Catalog pages">
          {filters.offset > 0 && (
            <Link
              className="secondary"
              to={shopPath({
                ...filters,
                offset: Math.max(0, filters.offset - filters.limit),
              })}
            >
              <ChevronLeft size={16} /> Previous
            </Link>
          )}
          <span>Page {Math.floor(filters.offset / filters.limit) + 1}</span>
          {listing.next_offset != null && (
            <Link
              className="secondary"
              to={shopPath({ ...filters, offset: listing.next_offset })}
            >
              Next <ChevronRight size={16} />
            </Link>
          )}
        </nav>
      )}
    </div>
  );
}

function FrameFacts({ frame }) {
  return (
    <dl className="facts">
      {[
        ["Shape", frame.frame_shape],
        ["Color", frame.frame_color],
        ["Material", frame.frame_material],
        ["Thickness", frame.frame_thickness],
        ["Construction", frame.frame_construction],
        ["Transparency", frame.frame_transparency],
        ["Size", frame.frame_size],
      ].map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ProductPage() {
  const product = useLoaderData();
  return <ProductDetails key={product.sku} product={product} />;
}

function ProductDetails({ product }) {
  const {
    user,
    cart,
    busy,
    changeCart,
    openAssistant,
    budget,
    selected,
    toggleComparison,
  } = useOutletContext();
  const [photo, setPhoto] = useState(product.image_url);
  const title = frameName(product);
  const hasItem = cart?.items.some(({ sku }) => sku === product.sku);
  const inComparison = selected.some(({ sku }) => sku === product.sku);
  return (
    <div className="store-page product-page">
      <Crumbs
        items={[
          [
            product.category === "eyeglasses" ? "Eyeglasses" : "Sunglasses",
            shopPath({ category: product.category }),
          ],
          [title],
        ]}
      />
      <div className="product-layout">
        <div>
          <div className="product-gallery-image frame-media">
            <FrameImage product={product} src={photo} />
          </div>
          <div className="thumbnails" aria-label="Product views">
            {product.images.map(({ url, image_type }) => (
              <button
                key={url}
                className="thumbnail frame-media"
                aria-pressed={photo === url}
                onClick={() => setPhoto(url)}
              >
                <img src={url} alt={`${image_type} view`} />
              </button>
            ))}
          </div>
        </div>
        <div className="product-summary">
          <p className="product-category">{product.category}</p>
          <h1>{title}</h1>
          <div className="product-price">
            <Credits value={product.price_credits} />
            <span>SKU {product.sku}</span>
          </div>
          <StockStatus frame={product} />
          <FrameFacts frame={product} />
          {product.variants.length > 1 && (
            <div className="variants">
              <h3>Variants</h3>
              {product.variants.map((variant) => (
                <Link
                  key={variant.sku}
                  className="secondary"
                  aria-current={
                    variant.sku === product.sku ? "page" : undefined
                  }
                  to={`/products/${variant.sku}`}
                >
                  {variant.frame_color || `SKU ${variant.sku}`}
                  {variant.stock_status === "out_of_stock" && " · Sold out"}
                </Link>
              ))}
            </div>
          )}
          <div className="product-actions">
            {hasItem ? (
              <Link className="primary" to="/bag">
                <ShoppingBag size={18} /> View in bag
              </Link>
            ) : (
              <button
                className="primary"
                disabled={busy || product.stock_status === "out_of_stock"}
                onClick={() => changeCart(product, 1)}
              >
                <ShoppingBag size={18} />{" "}
                {product.stock_status === "out_of_stock"
                  ? "Out of stock"
                  : "Add to bag"}
              </button>
            )}
            {product.try_on_available && (
              <Link className="secondary" to={tryOnPath([product.sku])}>
                Try on
              </Link>
            )}
            <Link
              className="secondary"
              to={similarPath(product.sku, {
                max_credits: budget,
                availability: "in_stock",
              })}
            >
              <Sparkles size={16} /> Find similar
            </Link>
          </div>
          {product.try_on_unavailable_reason && <p className="match-note">{product.try_on_unavailable_reason}</p>}
          <div className="product-links">
            <button
              className="text-button"
              aria-pressed={inComparison}
              disabled={!inComparison && selected.length >= 4}
              onClick={() => toggleComparison(product)}
            >
              {inComparison ? "Remove from comparison" : "Add to comparison"}
            </button>
            <button className="text-button" onClick={openAssistant}>
              Ask about this frame <ArrowRight size={15} />
            </button>
            {user?.role === "owner" && (
              <Link
                className="text-button"
                to={`/inventory?sku=${product.sku}`}
              >
                Manage stock
              </Link>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export function RecommendationsPage() {
  const { items, personalized_count: count } = useLoaderData();
  return (
    <div className="store-page">
      <Crumbs items={[["For you"]]} />
      <header className="page-heading">
        <h1>For you</h1>
        {items.length > 0 && (
          <p>
            {count
              ? "Picks informed by the frames you’ve viewed or bought."
              : "Catalog picks to get you started."}
          </p>
        )}
      </header>
      {items.length ? (
        <div className="product-grid">
          {items.map((item) => (
            <article
              key={item.sku}
              className="product-card"
              data-frame-sku={item.sku}
            >
              <Link
                className="product-image frame-media"
                to={`/products/${item.sku}`}
              >
                <FrameImage product={item} loading="lazy" />
              </Link>
              <div className="product-info">
                <Link className="product-title" to={`/products/${item.sku}`}>
                  {frameName(item)}
                </Link>
                <Credits value={item.price_credits} />
                <StockStatus frame={item} />
                {count > 0 && item.recommendation_source === "catalog" && (
                  <span className="match-note">Catalog pick</span>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <h2>No recommendations match these filters</h2>
          <Link className="secondary" to="/for-you">
            See all recommendations
          </Link>
        </div>
      )}
    </div>
  );
}

export function SimilarPage() {
  const { anchor, items } = useLoaderData();
  return (
    <div className="store-page">
      <Crumbs
        items={[
          [frameName(anchor), `/products/${anchor.sku}`],
          ["Similar frames"],
        ]}
      />
      <header className="page-heading">
        <h1>Similar frames</h1>
        <p>More designs like {frameName(anchor)}.</p>
      </header>
      {items.length ? (
        <div className="product-grid">
          {items.map((item) => (
            <article
              key={item.sku}
              className="product-card"
              data-frame-sku={item.sku}
            >
              <Link
                className="product-image frame-media"
                to={`/products/${item.sku}`}
              >
                <FrameImage product={item} loading="lazy" />
              </Link>
              <div className="product-info">
                <Link className="product-title" to={`/products/${item.sku}`}>
                  {frameName(item)}
                </Link>
                <Credits value={item.price_credits} />
                <StockStatus frame={item} />
                {Object.keys(item.matched_attributes).length > 0 && (
                  <span className="match-note">
                    Shares {Object.keys(item.matched_attributes).join(", ")}
                  </span>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : (
        <p className="status">No similar frames matched these filters.</p>
      )}
    </div>
  );
}

export function ComparePage() {
  const { items } = useLoaderData();
  const { selected } = useOutletContext();
  return (
    <div className="store-page">
      <Crumbs items={[["Shop", "/shop"], ["Compare frames"]]} />
      <header className="page-heading">
        <h1>Compare frames</h1>
        <p>Look at prices, shapes, and materials side by side.</p>
      </header>
      {items.length ? (
        <div
          className="comparison-page-grid"
          style={{ "--comparison-columns": items.length }}
        >
          {items.map((item) => (
            <article
              className="comparison-frame"
              key={item.sku}
              data-frame-sku={item.sku}
            >
              <Link
                className="product-image frame-media"
                to={`/products/${item.sku}`}
              >
                <FrameImage product={item} />
              </Link>
              <h2>{frameName(item)}</h2>
              <Credits value={item.price_credits} />
              <StockStatus frame={item} />
              <FrameFacts frame={item} />
              <Link className="text-button" to={`/products/${item.sku}`}>
                View frame <ArrowRight size={15} />
              </Link>
            </article>
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <h2>Choose at least two frames</h2>
          <Link
            className="primary"
            to={
              selected.length >= 2
                ? comparePath(selected.map(({ sku }) => sku))
                : "/shop"
            }
          >
            {selected.length >= 2 ? "Compare your selection" : "Browse frames"}{" "}
            <ArrowRight size={17} />
          </Link>
        </div>
      )}
    </div>
  );
}

export function QuickPreview({ frame, onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className="quick-preview-dialog"
      ref={ref}
      aria-label={`Preview: ${frameName(frame)}`}
      onCancel={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section className="dialog-inner">
        <div className="dialog-heading">
          <h2>{frameName(frame)}</h2>
          <button
            className="icon-button"
            aria-label="Close preview"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        <div className="detail-image frame-media">
          <FrameImage product={frame} />
        </div>
        <div className="inline-actions">
          <StockStatus frame={frame} />
          <Credits value={frame.price_credits} />
          <Link
            className="primary"
            to={`/products/${frame.sku}`}
            onClick={onClose}
          >
            View full details <ArrowRight size={17} />
          </Link>
        </div>
      </section>
    </dialog>
  );
}
