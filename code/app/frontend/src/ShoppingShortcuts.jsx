import React from 'react';
import { ArrowRight, Camera, Glasses, Search, ShoppingBag, Truck } from 'lucide-react';
import { Link } from 'react-router-dom';
import { tryOnPath } from './storeRoutes';

export function ShoppingShortcuts({ page, user, selected, inactive, getPage, run, send, changeCart, checkoutAction }) {
  const { view, frame, cart, checkout, busy, contactKind, tryOnFrames } = page;
  const browse = { label: 'Browse frames', to: '/shop', icon: Search };
  const bag = { label: 'View bag', to: '/bag', icon: ShoppingBag };
  const compare = (frames) => ({
    label: 'Compare frames', icon: Glasses,
    action: () => run('compare_products', { skus: frames.map(({ sku }) => sku) }),
  });
  const selectedComparison = selected.length >= 2 ? compare(selected) : null;
  const inBag = cart?.items ?? [];
  const hasStockIssue = inBag.some(({ stock_issue }) => stock_issue);
  let shortcuts;

  if (view === 'product' && frame) {
    const availability = () => ({ availability: 'in_stock', max_credits: getPage().context.max_credits });
    shortcuts = [
      inBag.some(({ sku }) => sku === frame.sku) ? bag : {
        label: 'Add to bag', icon: ShoppingBag,
        disabled: busy || frame.stock_status === 'out_of_stock', action: () => changeCart(frame, 1),
      },
      frame.try_on_available && { label: 'Try on', icon: Camera, to: tryOnPath([frame.sku]) },
      { label: 'Similar frames', icon: Search, action: () => run('recommend_similar', { sku: frame.sku, ...availability() }) },
      selectedComparison || {
        label: 'Compare with similar', icon: Glasses,
        action: () => run('compare_products', { skus: [frame.sku], alternative: availability() }),
      },
    ];
  } else if (view === 'bag') {
    shortcuts = user && inBag.length ? [
      !hasStockIssue && { label: 'Checkout', to: '/checkout', icon: ArrowRight },
      { label: 'Bag total', icon: ShoppingBag, action: () => send('How many pairs are in my bag?') },
      inBag.length >= 2 && inBag.length <= 4 && compare(inBag),
      browse,
    ] : [browse];
  } else if (view === 'checkout' || contactKind === 'checkout') {
    if (checkout?.step === 0) {
      shortcuts = [
        checkout.canAddAddress && { label: 'Add address', icon: Truck, action: () => checkoutAction('addAddress') },
        { label: 'Continue to lenses', icon: ArrowRight, disabled: !checkout.canContinue,
          action: () => checkoutAction('continueToLenses') },
        bag,
      ];
    } else if (checkout?.step === 1) {
      shortcuts = [
        { label: 'Review order', icon: ArrowRight, disabled: !checkout.canReview, action: () => checkoutAction('reviewOrder') },
        { label: 'Edit delivery', icon: Truck, disabled: !checkout.canEdit, action: () => checkoutAction('editDelivery') },
        bag,
      ];
    } else if (checkout?.step === 2) {
      shortcuts = [
        checkout.shortOnCredits && cart?.quantity === 1 && {
          label: 'Find a lower-priced frame', icon: Search, action: () => send('Find a lower-priced alternative.'),
        },
        { label: 'Edit delivery', icon: Truck, disabled: !checkout.canEdit, action: () => checkoutAction('editDelivery') },
        { label: 'Edit lenses', icon: Glasses, disabled: !checkout.canEdit, action: () => checkoutAction('editLenses') },
        bag,
      ];
    } else {
      shortcuts = [inBag.length ? bag : browse];
    }
  } else if (contactKind === 'address' || contactKind === 'prescription') {
    const label = contactKind === 'address' ? 'Save address' : 'Save prescription';
    shortcuts = [{ label, action: () => send(label) }];
  } else if (view === 'compare' || view === 'try-on') {
    const tryOnSelection = selected.filter(({ try_on_available }) => try_on_available);
    const compareSelection = tryOnFrames?.length > 1 ? compare(tryOnFrames) : null;
    shortcuts = [
      view === 'try-on' ? compareSelection : tryOnSelection.length >= 2 && {
        label: tryOnSelection.length === selected.length ? 'Try these on' : 'Try on eyeglasses',
        icon: Camera, to: tryOnPath(tryOnSelection.map(({ sku }) => sku)),
      },
      view === 'try-on' && { label: 'Manage photo', to: '/account', icon: Camera },
      browse,
      inBag.length > 0 && bag,
    ];
  } else {
    shortcuts = [
      view !== 'recommendations' && { label: 'For you', icon: Glasses, action: () => {
        const { category, max_credits } = getPage().context;
        return run('recommend_for_you', { category, max_credits });
      } },
      view !== 'catalog' && browse,
      selectedComparison,
      inBag.length > 0 && bag,
    ];
  }

  return <nav className="assistant-suggestions" aria-label="Shopping shortcuts">
    {shortcuts.filter(Boolean).map(({ label, icon: Icon, to, action, disabled }) => {
      const content = <>{Icon && <Icon size={15} aria-hidden="true" />}{label}</>;
      return to ? <Link key={label} to={to}>{content}</Link>
        : <button key={label} type="button" disabled={inactive || disabled} onClick={action}>{content}</button>;
    })}
  </nav>;
}
