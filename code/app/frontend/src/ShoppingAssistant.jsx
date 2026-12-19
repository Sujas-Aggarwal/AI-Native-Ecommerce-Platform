import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDown, ArrowRight, ArrowUp, ArrowUpRight, ChevronLeft, ChevronRight, Glasses, MessageSquarePlus, Mic, Square, X } from 'lucide-react';
import { assistantChat, formatCredits, frameName, stockLabel } from './api';
import { tryOnPath } from './storeRoutes';
import { ShoppingShortcuts } from './ShoppingShortcuts';
import { removeTab, useTabState } from './tabState';
import { useVoiceConversation } from './useVoiceConversation';
import './assistant.css';

const INITIAL = { role: 'assistant', text: 'What kind of frames are you looking for?' };
const TOOL_PROGRESS = {
  search_products: 'Searching the catalog…',
  recommend_similar: 'Finding visually similar frames…',
  recommend_for_you: 'Finding frames for you…',
  get_product_details: 'Opening frame details…',
  compare_products: 'Comparing your frames…',
  get_cart: 'Checking your bag…',
  get_wallet: 'Checking your credits…',
  get_delivery_estimate: 'Estimating delivery…',
  try_on_frames: 'Opening your private try-on…',
  review_checkout: 'Reviewing checkout…',
  get_checkout_options: 'Checking addresses, wearers, and lens choices…',
  propose_frame_purchase: 'Preparing the selected frame…',
  draft_address: 'Filling in your delivery address…',
  draft_prescription: 'Filling in your prescription…',
  prepare_checkout: 'Preparing your order for review…',
  set_cart_item: 'Preparing a bag update…',
  set_cart_items: 'Preparing your selected frames…',
};

const REVIEW_TITLES = { address: 'Review address', prescription: 'Review prescription', checkout: 'Review and pay' };
const CHECKOUT_CANCELLED = 'Checkout cancelled. I’ve opened your bag.';
const endsCheckout = (message) => message.role === 'assistant' &&
  (message.text === CHECKOUT_CANCELLED || message.text?.startsWith('Order placed. Paid '));
const checkoutReview = (message) => message.reviewLink && message.text === REVIEW_TITLES.checkout;
const PRIVATE_DETAILS = 'Private details entered for review.';
const RECENT_MESSAGE_LIMIT = 24;
const RECENT_TEXT_LIMIT = 12000;

function assistantHistory(turn) {
  const entries = turn.flatMap((message, index) => message.role && message.text && !message.outOfScope ? [{ ...message, sequence: index + 1 }] : []);
  let start = entries.length;
  let length = 0;
  while (start > 0 && entries.length - start < RECENT_MESSAGE_LIMIT) {
    const size = Math.min(entries[start - 1].text.length, 2000);
    if (length + size > RECENT_TEXT_LIMIT) break;
    length += size;
    start -= 1;
  }
  const cutoff = entries.findLastIndex(endsCheckout) + 1;
  const older = entries.slice(cutoff, start).filter(
    (message) => message.role === 'user' && message.text !== PRIVATE_DETAILS,
  );
  const earlierRequests = older.length > 12 ? [...older.slice(0, 3), ...older.slice(-9)] : older;
  return {
    messages: entries.slice(start).map(({ role, text, referenced_sku, referenced_skus, referenced_option, sequence }) => ({
      role, text: text.slice(0, 2000),
      referenced_sku, referenced_skus, referenced_option, sequence,
    })),
    earlier_requests: earlierRequests.map(({ text, referenced_sku, sequence }) => ({
      text: text.slice(0, 600), referenced_sku, sequence,
    })),
  };
}

function reviewSaveIntent(text) {
  const words = text.toLowerCase().replace(/[’']/g, '').replace(/[^a-z ]/g, ' ').replace(/ +/g, ' ').trim();
  const confirmation = /^(?:(?:yes|yeah|yep|ok|okay|looks good|all good|(?:ive|i have|i) reviewed (?:it|(?:my|the|this) (?:address|prescription))|i approve|i confirm|its correct|everything is correct|and) )+/;
  const prompt = words.replace(confirmation, '').replace(/ (?:nah |you know )?(?:i (?:already )?told you|i (?:already )?gave you) (?:my |the )?(?:(?:home|work) )?address$/, '');
  const request = /^(?:(?:please|can you|could you|go ahead and) )*(?:(?:save|confirm) (?:it|(?:this |the |my )?(?:(?:home |work )?address|prescription))|i (?:need|want) (?:it|(?:this |the |my )?(?:address|prescription)) (?:to be )?saved)(?: (?:please|now|for me))*$/;
  if (!request.test(prompt)) return null;
  const kinds = new Set(prompt.match(/\b(?:address|prescription)\b/g));
  return kinds.size > 1 ? null : { kind: [...kinds][0] };
}

function noPrescriptionChoice(text) {
  return /^(?:(?:no|yeah|yes|okay|ok) )*(?:i (?:do not|dont) (?:need|want) (?:a )?prescription(?: no prescription)?|no prescription|non[ -]prescription|without (?:a )?prescription)(?: (?:please|at all))*$/
    .test(text.toLowerCase().replace(/[’']/g, '').replace(/[,.!?]+/g, ' ').replace(/ +/g, ' ').trim());
}

function startsCheckout(text) {
  const words = text.toLowerCase().replace(/[’']/g, '').replace(/[.!?,]+/g, ' ').replace(/ +/g, ' ').trim();
  return /^(?:(?:okay|ok|no|yes|please|now|just|works|lets|do|i want to|id like to|can you|could you) )*(?:(?:go to|start|open|take me to|proceed to|continue to) )?(?:check ?out|check it out)(?: (?:please|now|for me))*$/.test(words);
}

function paymentIntent(text) {
  if (text.includes('?') && !/\b(?:can|could|would) you\b/i.test(text)) return false;
  const words = text.toLowerCase().replace(/[.!?,]+/g, ' ').replace(/ +/g, ' ').trim();
  return /^(?:(?:yes|yeah|yep|okay|ok|please|just|continue|i confirm|confirmed|confirm|go ahead(?: and)?|can you|could you|would you) )*(?:pay(?: for (?:it|the order))?(?: (?:with|using) (?:(?:the|my) )?(?:app )?credits)?|(?:complete|confirm) (?:the )?payment|place (?:the|my|this) order)(?: (?:now|please|for me))*$/.test(words);
}

function frameApprovalIntent(text) {
  const words = text.toLowerCase().replace(/[.!?,]+/g, ' ').replace(/ +/g, ' ').trim();
  return /^(?:(?:yes|yeah|okay|ok|please|sure) )*(?:yes|confirm(?: it)?|approve(?: it)?|that works|(?:get|add|buy) (?:it|this one|that one)|go ahead|proceed|(?:just )?do it)(?: (?:please|now|for me))*$/.test(words);
}

function eventFrames(event) {
  if (event.name === 'get_product_details') return [event.result];
  if (['search_products', 'compare_products', 'recommend_similar', 'recommend_for_you'].includes(event.name)) return event.result.items.slice(0, 12);
  return [];
}

function resultMessage(event) {
  const frames = eventFrames(event);
  if (frames.length) return { frames, source: event.name, replacementSku: event.replacement_sku };
  if (event.name === 'try_on_frames' && event.result.items?.length) {
    const shownSkus = event.result.items.map(({ sku }) => sku);
    return { role: 'assistant', tryOnLink: tryOnPath(shownSkus), shownSkus, source: event.name };
  }
  return null;
}

function spokenReply(messages, approval, issue) {
  let reply = issue;
  if (approval) {
    const target = approval.frame ? frameName(approval.frame) : approval.frames?.map(frameName).join(' and ');
    const operation = approval.replaces ? `replace ${frameName(approval.replaces)} with ${target}`
      : approval.quantity === 0 || approval.items?.every(({ quantity }) => quantity === 0) ? `remove ${target}`
        : `add ${target} to your bag`;
    reply ||= `Say confirm to ${operation}, or say dismiss.`;
  }
  const cards = messages.findLast((message) => message.frames?.length)?.frames;
  if (cards) reply ||= `I found ${cards.length} ${cards.length === 1 ? 'option' : 'options'}. Say an option number to choose.`;
  const answer = messages.findLast((message) => message.role === 'assistant' && message.text)?.text;
  const review = messages.findLast((message) => message.reviewLink && message.totalCredits != null);
  if (review) reply ||= `Your total is ${formatCredits(review.totalCredits)} credits. ${answer ?? ''}`;
  reply ||= answer ?? '';
  const cleaned = reply.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, '$1')
    .replace(/https?:\/\/\S+/g, '').replace(/[*`#]+/g, '').replace(/\s+/g, ' ').trim();
  const brief = cleaned.split(/(?<=[.!?])\s+/).slice(0, 2).join(' ');
  return brief.length <= 220 ? brief : `${brief.slice(0, 219).replace(/\s+\S*$/, '')}.`;
}

const OPTION_NUMBERS = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth', 'eleventh', 'twelfth'];

function showBagIntent(text) {
  const words = text.replace(/[’']/g, '').trim().replace(/[.!?]+$/, '');
  const direct = /^(?:please )?(?:show(?: me)?|open|get|view|take me to|whats in|what is in|see) (?:(?:my|the) )?(?:shopping )?(?:cart|bag|card)(?: please)?$/i;
  const contents = /^(?:which|what) (?:items?|frames?|pairs?) (?:are|is) in (?:my|the) (?:cart|bag)$/i;
  return direct.test(words) || contents.test(words);
}

function bagCountIntent(text) {
  const words = text.trim().replace(/[.!?]+$/, '');
  const count = /^how many (?:items?|frames?|pairs?|glasses)(?: are there| are| do i have)? in (?:my|the|a) (?:cart|bag)$/i;
  const empty = /^is (?:my|the) (?:cart|bag) empty$/i;
  return count.test(words) || empty.test(words);
}

function selectedOptions(text, skus) {
  if (!/\b(?:check ?out|add|get|buy|purchase|order)\b/i.test(text) ||
      /\b(?:compare|comparison|instead|actually|rather)\b/i.test(text)) return null;
  const options = [...text.toLowerCase().matchAll(/\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|\d{1,2}(?:st|nd|rd|th))\b/g)]
    .filter((match) => !/^\s+(?:saved\s+)?(?:home\s+|work\s+)?address\b/i.test(text.slice(match.index + match[0].length)));
  if (options.length < 2) return null;
  const joined = options.slice(1).every((match, index) =>
    /^\s*(?:(?:one|frame|pair|option|card)s?\s*)?(?:,\s*|and\s+)(?:and\s+)?(?:the\s+)?$/i
      .test(text.slice(options[index].index + options[index][0].length, match.index)));
  if (!joined) return null;
  const positions = options.map(([value]) => /^\d/.test(value) ? Number.parseInt(value, 10) - 1 : OPTION_NUMBERS.indexOf(value));
  if (positions.some((position) => !skus?.[position])) return { missing: true };
  if (new Set(positions).size < 2) return null;
  return { skus: [...new Set(positions.map((position) => skus[position]))] };
}

function referencedFrame(text, context, sets, latest, selectedSku, choosingAddress) {
  const explicitSku = text.match(/\bsku\s*#?(\d+)\b/i);
  if (explicitSku) return { sku: Number(explicitSku[1]) };
  if (choosingAddress && !/\b(?:frame|glasses|pair|eyeglasses|sunglasses|card|sku)\b/i.test(text)) return null;
  if (/\b(?:earlier|older|previous|original) (?:list|set|results|recommendations|options)\b/i.test(text)) return null;
  const positions = [...text.matchAll(/\b(second[ -]to[ -]last|second[ -]last|penultimate|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|last|\d{1,2}(?:st|nd|rd|th))\b/gi)];
  const mentioned = positions.filter((match) => /^\s+(?:one|frame|pair|option|card)\b/i.test(text.slice(match.index + match[0].length)));
  if (mentioned.length > 1 && /\b(compare|comparison|side[ -]by[ -]side)\b/i.test(text)) return null;
  const corrected = /\b(no|instead|actually|rather)\b/i.test(text);
  const trailingOrdinal = positions.at(-1);
  const namedFrame = /\b(?:frame|glasses|eyeglasses|sunglasses|pair)\b/i.test(text);
  const position = (corrected ? mentioned.at(-1) : mentioned[0])?.[1].toLowerCase()
    ?? text.match(/\b(?:option|card)\s+(\d{1,2})\b/i)?.[1]
    ?? (namedFrame && trailingOrdinal && /^[.!,?\s]*$/.test(text.slice(trailingOrdinal.index + trailingOrdinal[0].length))
      ? trailingOrdinal[1].toLowerCase() : undefined);
  if (position) {
    const tryOn = /\b(?:from|in) (?:the |that |this )?try[ -]on(?: set| results)?\b/i.test(text);
    const onPage = /\b(?:on (?:this|the) page|in the (?:browser|grid|catalog))\b/i.test(text);
    const ordered = (onPage || context.view === 'try-on' ? context.visible_skus
      : sets.findLast((set) => !tryOn || set.source === 'try_on_frames')?.skus)
      || context.visible_skus || [];
    const index = /^\d/.test(position) ? Number.parseInt(position, 10) - 1
      : position === 'last' ? ordered.length - 1
        : OPTION_NUMBERS.includes(position) ? OPTION_NUMBERS.indexOf(position) : ordered.length - 2;
    return { sku: index >= 0 ? ordered[index] : undefined, position: index + 1 };
  }
  const words = ` ${text.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()} `;
  const namedMatches = latest?.frames.flatMap((frame, index) => {
    if (context.view === 'try-on' && !context.visible_skus?.includes(frame.sku)) return [];
    const color = frame.frame_color?.toLowerCase();
    const shape = frame.frame_shape?.toLowerCase();
    const identified = color && shape && words.includes(` ${color} ${shape} `);
    return identified && !words.includes(` not ${color} `) ? [{ sku: frame.sku, position: index + 1 }] : [];
  });
  if (namedMatches?.length === 1) return namedMatches[0];
  if (/\b(pointing|hovering|cursor)\b/i.test(text) && context.highlighted_sku) return { sku: context.highlighted_sku };
  if (/\b(?:(?:this|that) (?:one|frame|pair)|(?:get|buy|purchase|order|add|check ?out) (?:it|this|that))\b/i.test(text)) {
    const sku = context.view === 'try-on' ? context.active_sku
      : selectedSku ?? (context.view === 'product' ? context.active_sku : null);
    return sku ? { sku } : null;
  }
  return null;
}

function LensMark() {
  return <span className="assistant-lens" aria-hidden="true"><Glasses size={19} strokeWidth={1.55} /></span>;
}

function Welcome({ onPrompt }) {
  return <div className="assistant-welcome">
    <div className="assistant-welcome-art" aria-hidden="true" />
    <h3>What kind of frames are you looking for?</h3>
    <div className="assistant-starters">
      <button type="button" onClick={() => onPrompt('Find me some everyday frames.')}>
        Find everyday frames <ArrowUpRight size={15} aria-hidden="true" />
      </button>
      <button type="button" onClick={() => onPrompt('Show me frames under 5,000 credits.')}>
        Frames under 5,000 credits <ArrowUpRight size={15} aria-hidden="true" />
      </button>
    </div>
  </div>;
}

function FrameResults({ frames, onOpen }) {
  const track = useRef(null);
  const [edges, setEdges] = useState({ start: true, end: true });

  function updateEdges() {
    const { scrollLeft, scrollWidth, clientWidth } = track.current;
    const start = scrollLeft < 2;
    const end = scrollWidth - scrollLeft - clientWidth < 2;
    setEdges((previous) => previous.start === start && previous.end === end ? previous : { start, end });
  }

  useEffect(() => {
    const observer = new ResizeObserver(updateEdges);
    observer.observe(track.current);
    return () => observer.disconnect();
  }, []);

  function move(direction) {
    const list = track.current;
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    list.scrollBy({ left: direction * list.clientWidth * 0.8, behavior: smooth ? 'smooth' : 'instant' });
  }

  return <div className="assistant-frame-results">
    {frames.length > 1 && <div className="assistant-frame-controls">
      <span>{frames.length} options</span>
      {!(edges.start && edges.end) && <>
        <button type="button" aria-label="Previous frame options" disabled={edges.start} onClick={() => move(-1)}><ChevronLeft size={16} /></button>
        <button type="button" aria-label="More frame options" disabled={edges.end} onClick={() => move(1)}><ChevronRight size={16} /></button>
      </>}
    </div>}
    <div className="assistant-frames" ref={track} onScroll={updateEdges}>
      {frames.map((frame, index) => <button type="button" className="assistant-frame-card" key={frame.sku} data-frame-sku={frame.sku}
        onClick={() => onOpen(frame.sku)}>
        <span className="assistant-frame-photo frame-media">
          {frame.image_url ? <img src={frame.image_url} alt="" loading="lazy" />
            : <Glasses size={32} strokeWidth={1.2} aria-hidden="true" />}
        </span>
        <span className="assistant-frame-description">
          <small className="assistant-frame-option">Option {index + 1}{frame.frame_thickness ? ` · ${frame.frame_thickness}` : ''}</small>
          <strong>{frameName(frame)}</strong>
          <span className="assistant-frame-price">{formatCredits(frame.price_credits)} credits</span>
          {stockLabel(frame) && <small className="assistant-frame-stock" data-stock={frame.stock_status}>{stockLabel(frame)}</small>}
          <ArrowUpRight className="assistant-frame-arrow" size={16} aria-hidden="true" />
        </span>
      </button>)}
    </div>
  </div>;
}

export function ShoppingAssistant({
  open, onOpen, onClose, user, getPage, applyTool, runTool, selected, shortcutPage, changeCart, checkoutAction,
  openAccount, saveContactReview, openCheckout, latestOrder, checkoutCancellation, cancelCheckout, mode, onModeChange,
  onNewChat, shoppingFrames, shoppingPanelKey, shoppingPanel,
}) {
  const identity = user?.id || 'guest';
  const chatKey = `shop-chat-${identity}`;
  const draftKey = `shop-draft-${identity}`;
  const checkoutKey = `shop-assistant-checkout-${identity}`;
  const [messages, updateMessages] = useTabState(chatKey, [INITIAL]);
  const [checkout, setCheckout] = useTabState(checkoutKey, null);
  const lastOrder = useRef(latestOrder?.order_id);

  const currentMessages = useRef(messages);
  function setMessages(update) {
    const messages = typeof update === 'function' ? update(currentMessages.current) : update;
    currentMessages.current = messages;
    updateMessages(messages);
  }
  const [draft, setDraft] = useTabState(draftKey, '');
  const [phase, setPhase] = useState('');
  const [issue, updateIssue] = useState('');
  const [approval, updateApproval] = useState(null);
  const currentIssue = useRef('');
  const currentApproval = useRef(null);
  function setIssue(value) {
    currentIssue.current = value;
    updateIssue(value);
  }
  function setApproval(value) {
    currentApproval.current = value;
    updateApproval(value);
  }
  const input = useRef(null);
  const launcher = useRef(null);
  const surface = useRef(null);
  const dock = useRef(null);
  const log = useRef(null);
  const inlinePanel = useRef(null);
  const followConversation = useRef(true);
  const [showLatest, setShowLatest] = useState(false);
  const request = useRef(null);
  const chatGeneration = useRef(0);
  const voice = useVoiceConversation({
    onError: setIssue,
    async onTurn(text, controller) {
      const start = currentMessages.current.length;
      await send(text, controller);
      if (controller.signal.aborted) return '';
      return spokenReply(currentMessages.current.slice(start), currentApproval.current, currentIssue.current);
    },
  });

  function recordPurchase(order) {
    if (lastOrder.current === order.order_id) return '';
    lastOrder.current = order.order_id;
    const text = `Order placed. Paid ${formatCredits(order.total_credits)} credits. Thank you for shopping with Lenskart. Your receipt is ready.`;
    setCheckout(null);
    setApproval(null);
    setMessages((current) => [...current, {
      role: 'assistant', text, orderLink: `/orders/${order.order_id}`,
    }]);
    return text;
  }

  useEffect(() => {
    if (!latestOrder) return;
    const text = recordPurchase(latestOrder);
    if (text) voice.announce(text, latestOrder.soundFinished);
  }, [latestOrder]);

  function resetCheckout() {
    setCheckout(null);
    setApproval(null);
    setMessages((current) => current.at(-1)?.text === CHECKOUT_CANCELLED ? current : [
      ...current, { role: 'assistant', text: CHECKOUT_CANCELLED },
    ]);
  }

  const lastCancellation = useRef(checkoutCancellation);
  useEffect(() => {
    if (lastCancellation.current === checkoutCancellation) return;
    lastCancellation.current = checkoutCancellation;
    if (request.current) {
      stopWork();
      setPhase('');
    }
    resetCheckout();
  }, [checkoutCancellation]);

  function stopWork() {
    voice.stop();
    request.current?.abort();
    request.current = null;
  }

  useEffect(() => () => request.current?.abort(), []);
  useLayoutEffect(() => {
    const panel = dock.current;
    function measure() {
      const height = panel.offsetHeight;
      panel.parentElement.style.setProperty('--assistant-compact-height', `${height + 2}px`);
      document.body.style.setProperty('--shopping-dock-height', `${height}px`);
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(panel);
    return () => {
      observer.disconnect();
      document.body.style.removeProperty('--shopping-dock-height');
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const mobile = window.matchMedia('(max-width: 680px), (pointer: coarse)').matches;
    if (mobile || mode === 'voice') dock.current?.focus({ preventScroll: true });
    else input.current?.focus({ preventScroll: true });

    const viewport = window.visualViewport;
    if (!viewport || !mobile) return;
    const container = surface.current;
    const surfaces = [container, container.closest('.assistant-workspace')].filter(Boolean);
    function clearKeyboard() {
      for (const target of surfaces) {
        target.style.removeProperty('--assistant-keyboard');
        target.style.removeProperty('--assistant-available-height');
      }
    }
    function fitKeyboard() {
      const inset = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      if (inset > 75 && viewport.scale === 1) {
        for (const target of surfaces) {
          target.style.setProperty('--assistant-keyboard', `${inset}px`);
          target.style.setProperty('--assistant-available-height', `${viewport.height}px`);
        }
      } else clearKeyboard();
    }
    fitKeyboard();
    viewport.addEventListener('resize', fitKeyboard);
    viewport.addEventListener('scroll', fitKeyboard);
    return () => {
      viewport.removeEventListener('resize', fitKeyboard);
      viewport.removeEventListener('scroll', fitKeyboard);
      clearKeyboard();
    };
  }, [open, mode]);

  function onLogScroll() {
    const { scrollHeight, scrollTop, clientHeight } = log.current;
    const atLatest = scrollHeight - scrollTop - clientHeight < 40;
    followConversation.current = atLatest;
    setShowLatest(!atLatest);
  }

  function jumpToLatest() {
    followConversation.current = true;
    setShowLatest(false);
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }

  useLayoutEffect(() => {
    if (open && followConversation.current) jumpToLatest();
  }, [open, messages, approval, issue]);

  useLayoutEffect(() => {
    if (!open || mode !== 'full' || !shoppingPanelKey || !inlinePanel.current || !log.current) return;
    const panelTop = inlinePanel.current.getBoundingClientRect().top;
    log.current.scrollTop += panelTop - log.current.getBoundingClientRect().top - 12;
  }, [open, mode, shoppingPanelKey]);

  function close() {
    stopWork();
    setApproval(null);
    setIssue('');
    setPhase('');
    onClose();
    requestAnimationFrame(() => launcher.current?.focus({ preventScroll: true }));
  }

  function startNewChat() {
    followConversation.current = true;
    setShowLatest(false);
    chatGeneration.current += 1;
    stopWork();
    removeTab(chatKey);
    removeTab(draftKey);
    removeTab(checkoutKey);
    const welcome = [INITIAL];
    currentMessages.current = welcome;
    setMessages(welcome);
    setDraft('');
    setCheckout(null);
    if (mode === 'full') onNewChat();
    setApproval(null);
    setIssue('');
    setPhase('');
    input.current?.focus({ preventScroll: true });
  }

  async function send(value, activeRequest = null) {
    const text = value.trim().slice(0, 2000);
    if (!text || (request.current && request.current !== activeRequest)) return;
    jumpToLatest();
    if (/^(?:(?:please|yes|yeah|okay) )*(?:cancel|stop|discard) (?:(?:the|this|my) )?check ?out(?: please)?[.! ]*$/i.test(text)) {
      setMessages((current) => [...current, { role: 'user', text }]);
      setDraft('');
      setIssue('');
      setPhase('Cancelling checkout…');
      try {
        await cancelCheckout();
        resetCheckout();
      } catch (error) {
        setIssue(error.message);
      } finally {
        setPhase('');
      }
      return;
    }
    const bagCount = bagCountIntent(text);
    const explicitBag = bagCount || showBagIntent(text);
    const bagOnly = /^(?:(?:just|at least|only) )?add (?:it|this one|that one|(?:the|those|both) frames) to (?:my|the) (?:cart|bag)(?: (?:for now|at least|only|please))*[.! ]*$/i.test(text) &&
      /\b(?:just|at least|for now|only)\b/i.test(text);
    if (approval && /^(?:no|dismiss|cancel(?: that)?|never mind)[.! ]*$/i.test(text)) {
      setApproval(null);
      setDraft('');
      setIssue('');
      setMessages((current) => [...current, { role: 'user', text }, { role: 'assistant', text: 'I dismissed the bag update.' }]);
      return;
    }
    if (!explicitBag && approval && (frameApprovalIntent(text) || (approval.configuration && startsCheckout(text)) || bagOnly)) {
      setDraft('');
      setMessages((current) => [...current, { role: 'user', text }]);
      await approve(bagOnly, activeRequest?.signal);
      return;
    }
    const controller = activeRequest || new AbortController();
    request.current = controller;
    const { context, revision } = getPage();
    const previous = currentMessages.current;
    const shownSets = previous.flatMap(({ frames, shownSkus, source }, index) => {
      const skus = shownSkus ?? frames?.map(({ sku }) => sku);
      return skus?.length && source ? [{ source, sequence: index + 1, skus }] : [];
    }).slice(-8);
    const latest = showPageFrames ? { frames: shoppingFrames } :
      previous.findLast((message) => message.frames?.length > 1 && message.source)
      || previous.findLast((message) => message.frames?.length && message.source);
    if (showPageFrames) shownSets.push({ source: 'search_products', skus: shoppingFrames.map(({ sku }) => sku) });
    const selectableSkus = context.view === 'try-on' ? context.visible_skus : latest?.frames.map(({ sku }) => sku);
    const selection = user && !explicitBag ? selectedOptions(text, selectableSkus) : null;
    const selectedSku = previous.findLast((message) => message.referenced_sku)?.referenced_sku;
    const choosingAddress = Boolean(checkout?.address_candidates?.length) ||
      /\b(?:which (?:saved )?(?:work |home )?address|which .*address to use)\b/i.test(
        previous.findLast((message) => message.role === 'assistant')?.text || '',
      );
    const reference = explicitBag || selection ? null : referencedFrame(text, context, shownSets, latest, selectedSku, choosingAddress);
    const unavailableSku = previous.findLast((message) => message.unavailableSku)?.unavailableSku
      || previous.findLast((message) => message.frames?.some((frame) => frame.stock_status === 'out_of_stock'))
        ?.frames.find((frame) => frame.stock_status === 'out_of_stock')?.sku;
    const preferredSku = /\b(?:out of stock|sold[ -]out)\b.*\b(?:better|prefer|like)\b/i.test(text) ? unavailableSku
      : previous.findLast((message) => message.preferredSku)?.preferredSku;
    const saveIntent = reviewSaveIntent(text);
    const skipPrescription = !checkout && noPrescriptionChoice(text);
    const turn = [...previous, { role: 'user', text, referenced_sku: reference?.sku,
      referenced_skus: selection?.skus, referenced_option: reference?.sku ? reference.position : undefined,
      preferredSku }];
    setMessages(turn);
    setDraft('');
    if (approval && (
      (reference?.sku && approval.frame?.sku && reference.sku !== approval.frame.sku)
      || /\b(?:not (?:this|that|the [a-z]+) (?:one|frame)|wrong (?:one|frame|pair)|don['’]t add)\b/i.test(text)
    )) setApproval(null);
    setIssue('');
    const wantsPayment = paymentIntent(text);
    setPhase(wantsPayment ? 'Opening checkout…' : saveIntent ? 'Saving the reviewed details…' : 'Working on your request…');
    try {
      if (explicitBag) {
        if (!user) {
          openAccount();
          return;
        }
        const bag = await runTool('get_cart', {}, { signal: controller.signal, silent: bagCount });
        if (!controller.signal.aborted) setMessages((current) => [...current, {
          role: 'assistant', text: (bag.quantity ? `Your bag has ${bag.quantity} ${bag.quantity === 1 ? 'pair' : 'pairs'}, totaling ${formatCredits(bag.total_credits)} credits.`
            : 'Your bag is empty.') + (bagCount ? '' : ' I’ve opened it for you.'),
        }]);
        return;
      }
      if (selection?.missing) {
        setMessages((current) => [...current, { role: 'assistant', text: `I can only select from the numbered cards shown above. That set has ${selectableSkus?.length || 0} options.` }]);
        return;
      }
      if (reference?.position != null && !reference.sku && /\b(?:get|buy|purchase|add)\b/i.test(text)) {
        setMessages((current) => [...current, {
          role: 'assistant', text: 'I can’t find that option in the displayed set. Which numbered card did you mean?',
        }]);
        return;
      }
      if (wantsPayment) {
        openCheckout();
        setMessages((current) => [...current, {
          role: 'assistant',
          text: 'Review your order and select “Place order with credits” yourself on the checkout page.',
        }]);
        return;
      }
      if (saveIntent || skipPrescription) {
        const kind = saveIntent?.kind || (skipPrescription ? 'address' : undefined);
        const links = kind ? previous.filter((message) => message.reviewLink && message.text === REVIEW_TITLES[kind])
          .map(({ reviewLink }) => reviewLink) : [];
        const result = await saveContactReview(kind, links, { openOnly: skipPrescription, signal: controller.signal });
        if (result) {
          if (!controller.signal.aborted) {
            const response = result.status === 'saved' ? `Your ${result.kind} was saved.`
              : result.message || `The ${result.kind} is already being saved.`;
            setMessages((current) => [...current, { role: 'assistant', text: response }]);
          }
          return;
        }
      }
      const addressReviewLink = previous.findLast((message) => message.text === REVIEW_TITLES.address && message.reviewLink)?.reviewLink;
      const { highlighted_sku, ...shopContext } = context;
      await assistantChat({
        ...assistantHistory(turn),
        voice: Boolean(activeRequest),
        context: { ...shopContext, shown_sets: shownSets.slice(-8), checkout, selected_sku: reference?.sku ?? selectedSku,
          unavailable_sku: unavailableSku, preferred_sku: preferredSku,
          replacement_sku: latest?.frames.some(({ sku }) => sku === reference?.sku) ? latest.replacementSku : undefined,
          address_draft_id: context.address_draft_id || addressReviewLink?.split('/').at(-1),
        },
      }, controller.signal, (event) => {
        if (controller.signal.aborted) return;
        if (event.type === 'message') {
          if (event.scope_blocked) setApproval(null);
          setMessages((current) => [
            ...(event.scope_blocked ? current.map((message, index) => index === turn.length - 1
              ? { ...message, outOfScope: true } : message) : current),
            { role: 'assistant', text: event.text },
          ]);
        } else if (event.type === 'checkout') {
          setCheckout(event.choices);
        } else if (event.type === 'selection') {
          setMessages((current) => [...current, { unavailableSku: event.unavailable_sku }]);
        } else if (event.type === 'progress') {
          setPhase(TOOL_PROGRESS[event.name] || 'Using a shopping tool…');
        } else if (event.type === 'tool') {
          if (['set_cart_item', 'set_cart_items'].includes(event.name)) setApproval(null);
          applyTool(event, revision);
          const result = resultMessage(event);
          if (result) setMessages((current) => [...current, result]);
          setPhase('Putting your results together…');
        } else if (event.type === 'review') {
          const { kind, action_id: id } = event.action;
          const name = { address: 'draft_address', prescription: 'draft_prescription', checkout: 'prepare_checkout' }[kind];
          applyTool({ name, result: event.action }, revision);
          const reviewLink = kind === 'checkout' ? '/checkout' : `/review/${id}`;
          const checkoutId = event.action.checkout_id;
          setMessages((current) => current.some((message) => checkoutId
            ? message.checkoutId === checkoutId : message.reviewLink === reviewLink && !message.checkoutId) ? current : [
            ...current, { role: 'assistant', text: REVIEW_TITLES[kind], reviewLink, checkoutId, totalCredits: event.action.total_credits },
          ]);
        } else if (event.type === 'approval') {
          setApproval({ ...event.arguments, frame: event.frame, frames: event.frames, configuration: event.configuration,
            purchase: event.purchase, replaces: event.replaces, checkoutPreferences: event.checkout_preferences });
          setPhase('Finishing your request…');
        }
      });
    } catch (error) {
      if (!controller.signal.aborted) setIssue(error.message);
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPhase('');
      }
    }
  }

  async function shortcut(name, args) {
    if (request.current || phase) return null;
    const generation = chatGeneration.current;
    const isCurrent = () => generation === chatGeneration.current;
    setIssue('');
    setPhase(TOOL_PROGRESS[name]);
    try {
      const result = await runTool(name, args, { isCurrent });
      if (!isCurrent()) return null;
      const message = resultMessage({ name, result });
      if (message) setMessages((current) => [...current, message]);
      else if (['search_products', 'recommend_similar', 'recommend_for_you'].includes(name)) setMessages((current) => [...current,
        { role: 'assistant', text: 'No frames matched that search.' }]);
      return result;
    } catch (error) {
      if (isCurrent()) setIssue(error.message);
      return null;
    } finally {
      if (isCurrent()) setPhase('');
    }
  }

  async function approve(bagOnly = false, signal) {
    if (!approval || phase) return;
    const generation = chatGeneration.current;
    const { frame, frames, configuration, sku, quantity, items, replaces,
      expected_revision, checkoutPreferences } = approval;
    const removal = items?.every((item) => item.quantity === 0);
    const isCurrent = () => generation === chatGeneration.current && !signal?.aborted;
    const continueCheckout = !bagOnly && configuration;
    setApproval(null);
    setIssue('');
    setPhase(continueCheckout ? 'Preparing checkout…' : 'Updating your bag…');
    let bagUpdated = false;
    try {
      const bag = await runTool(items ? 'set_cart_items' : 'set_cart_item', items ? { items, expected_revision } : { sku, quantity },
        { frame, isCurrent, signal });
      bagUpdated = true;
      if (!isCurrent()) return;
      const confirmedChoices = bagOnly ? null : configuration;
      if (!bagOnly && bag.quantity === 1 && (checkoutPreferences || ((replaces || removal) && checkout))) {
        const options = await runTool('get_checkout_options', {}, { silent: true, isCurrent, signal });
        if (!isCurrent()) return;
        if (options.cart.quantity === 1 && options.cart.items[0].sku === bag.items[0].sku) {
          setCheckout({ ...checkout, ...checkoutPreferences, revision: options.revision, purchase_skus: [bag.items[0].sku] });
        }
      }
      if (!isCurrent()) return;
      if (confirmedChoices) {
        const review = await runTool('prepare_checkout', confirmedChoices, { isCurrent, signal });
        if (!isCurrent()) return;
        setMessages((current) => [...current, {
          role: 'assistant', text: 'Review and pay', reviewLink: '/checkout', checkoutId: review.checkout_id, totalCredits: review.total_credits,
        }, { role: 'assistant', text: review.balance_credits < review.total_credits
          ? 'Your selection is in the bag, and the review has your checkout choices. The current balance is too low to pay.'
          : 'Your order is ready. Review the total and select “Place order with credits” on the checkout page.' }]);
      } else {
        const summary = replaces ? `I replaced ${frameName(replaces)} with ${frameName(frame)} in your bag.`
          : removal ? `I removed ${frameName(frame)} from your bag.`
          : items ? `Bag updated for ${frames.map(frameName).join(' and ')}.`
          : quantity ? `${frame ? frameName(frame) : 'That frame'} is in your bag.` : 'I removed that frame from your bag.';
        setMessages((current) => [...current, {
          role: 'assistant',
          text: summary,
          checkoutLink: bag.quantity > 0,
        }]);
      }
    } catch (error) {
      if (isCurrent()) setIssue(bagUpdated ? `Your bag was updated. ${error.message}` : error.message);
    } finally {
      if (generation === chatGeneration.current) setPhase('');
    }
  }

  const currentReview = messages.findLastIndex((message) => checkoutReview(message) || endsCheckout(message));
  const status = phase || voice.status;
  const activity = voice.status === 'Listening…' ? 'listening' : voice.status === 'Speaking…' ? 'speaking' : status ? 'working' : 'idle';

  function toggleMic() {
    if (voice.status) voice.stop();
    else if (!phase && !request.current) {
      setIssue('');
      voice.start();
    }
  }

  const full = mode === 'full';
  const voiceOnly = mode === 'voice';
  const latestReply = messages.findLastIndex((message, index) => index > 0 && message.role === 'assistant' &&
    !message.frames && (message.text || message.reviewLink || message.tryOnLink || message.orderLink) &&
    (!checkoutReview(message) || index === currentReview));
  const lastCards = messages.findLast((message) => message.frames?.length)?.frames ?? [];
  const showPageFrames = full && Boolean(shoppingFrames?.length) &&
    (lastCards.length !== shoppingFrames.length || shoppingFrames.some((frame, index) => frame.sku !== lastCards[index]?.sku));
  const welcome = full && !shoppingPanel && !showPageFrames && messages.length === 1 &&
    messages[0].text === INITIAL.text && !approval && !issue;
  const latestReceipt = voiceOnly && messages.findLast((message) => message.orderLink);
  const showConversation = full || (!voiceOnly && (latestReply >= 0 || approval)) || issue || latestReceipt;

  function selectMode(next) {
    if (mode === next) return;
    if (mode === 'voice') voice.stop();
    onModeChange(next);
    if (next === 'voice') {
      setIssue('');
      voice.start();
    }
  }

  function launchAssistant() {
    onOpen();
    if (voiceOnly) voice.start();
  }

  return <div ref={surface} className="assistant-surface" data-mode={mode} data-open={open} data-activity={activity}>
    <button ref={launcher} className="assistant-launcher" aria-label="Open shopping assistant"
      aria-controls="shopping-assistant-dock" aria-expanded={open} aria-hidden={open} tabIndex={open ? -1 : 0}
      type="button" onClick={launchAssistant}>
      <LensMark />
      <span>Ask Lenskart</span>
      <ArrowUpRight size={16} strokeWidth={1.55} aria-hidden="true" />
    </button>

    <section ref={dock} id="shopping-assistant-dock" className="assistant-dock" aria-label="Shopping assistant"
      tabIndex={-1} inert={!open} aria-hidden={!open} onKeyDown={(event) => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); }
      }}>
      <div className="assistant-heading">
        <LensMark />
        <div className="assistant-heading-copy">
          <h2>Ask Lenskart</h2>
          {status && <div className="assistant-phase" role="status">
            <span className="assistant-pulse" aria-hidden="true"><i /><i /><i /><i /></span>
            <span>{status}</span>
          </div>}
        </div>
        <div className="assistant-modes" role="group" aria-label="Assistant mode">
          {Object.entries({ compact: 'Compact', full: 'Full screen', voice: 'Voice' }).map(([value, label]) =>
            <button key={value} type="button" aria-pressed={mode === value} onClick={() => selectMode(value)}>{label}</button>)}
        </div>
        {!voiceOnly && <button className="assistant-new-chat" type="button" onClick={startNewChat} aria-label="New chat" title="New chat">
          <MessageSquarePlus size={16} aria-hidden="true" /> <span>New chat</span>
        </button>}
        <button className="icon-button assistant-close" type="button" aria-label="Close shopping assistant" onClick={close}><X size={19} /></button>
      </div>
      {showConversation && <div className="assistant-conversation">
        <div className="assistant-log" ref={log} role="log" aria-live="polite" aria-label="Assistant conversation"
          data-welcome={welcome} onScroll={onLogScroll}>
          {welcome && <Welcome onPrompt={(text) => { voice.stop(); send(text); }} />}
          {latestReceipt && <Link className="assistant-message-link" to={latestReceipt.orderLink}>
            View receipt <ArrowRight size={14} aria-hidden="true" />
          </Link>}
          {!voiceOnly && messages.map((message, index) => (!full && index !== latestReply) ||
            (index === 0 && message.text === INITIAL.text) ? null : message.frames
            ? <FrameResults key={index} frames={message.frames} onOpen={(sku) => shortcut('get_product_details', { sku })} />
            : message.role && (!checkoutReview(message) || index === currentReview) &&
            <div key={index} className={`assistant-message ${message.role}`}>
              {message.reviewLink ? <Link className="assistant-message-link" to={message.reviewLink}>
                {message.text}<ArrowRight size={14} aria-hidden="true" />
              </Link> : message.text && <p>{message.text}</p>}
              {message.tryOnLink && <Link className="assistant-message-link" to={message.tryOnLink}>View try-on <ArrowRight size={14} aria-hidden="true" /></Link>}
              {message.orderLink && <Link className="assistant-message-link" to={message.orderLink}>View receipt <ArrowRight size={14} aria-hidden="true" /></Link>}
              {message.referenced_sku && <small className="assistant-reference">
                {message.referenced_option ? `Option ${message.referenced_option}` : `Frame ${message.referenced_sku}`}
              </small>}
              {message.checkoutLink && <Link className="assistant-message-link" to="/checkout">Review checkout <ArrowRight size={14} aria-hidden="true" /></Link>}
              {message.profileLink && <button className="text-button" onClick={openAccount}>
                {user ? 'Manage try-on photo' : 'Sign in to save a photo'}
              </button>}
            </div>)}
          {showPageFrames && <FrameResults frames={shoppingFrames} onOpen={(sku) => shortcut('get_product_details', { sku })} />}
          {!voiceOnly && approval && <div className="assistant-approval">
            {full && approval.frame?.image_url && <span className="assistant-frame-image frame-media">
              <img src={approval.frame.image_url} alt={frameName(approval.frame)} />
            </span>}
            <span>{approval.replaces
              ? `Replace ${frameName(approval.replaces)} (${formatCredits(approval.replaces.price_credits)} credits) with ${frameName(approval.frame)} (${formatCredits(approval.frame.price_credits)} credits)?`
              : approval.items?.every((item) => item.quantity === 0)
              ? `Remove ${frameName(approval.frame)} from your bag?`
              : approval.items
              ? `Update your bag for ${approval.frames.map(frameName).join(' and ')}?`
              : approval.quantity
              ? approval.configuration
                ? `Continue to checkout with ${approval.frame ? frameName(approval.frame) : `SKU ${approval.sku}`}?`
                : `Add ${approval.frame ? frameName(approval.frame) : `SKU ${approval.sku}`} to your bag (qty ${approval.quantity})?`
              : `Remove ${approval.frame ? frameName(approval.frame) : `SKU ${approval.sku}`} from your bag?`}
              {approval.purchase && <small className="assistant-purchase-details">
                {approval.purchase.lens_name} · {approval.purchase.wearer || 'No prescription'} · {approval.purchase.delivery_label} · {formatCredits(approval.purchase.total_credits)} credits
              </small>}
            </span>
            <button className="secondary" onClick={() => approve()} disabled={Boolean(phase)}>Confirm</button>
            <button className="text-button" onClick={() => setApproval(null)}>Dismiss</button>
          </div>}
          {issue && <p className="assistant-error" role="alert">{issue}</p>}
          {full && shoppingPanel && <div className="assistant-inline-result" ref={inlinePanel}>{shoppingPanel}</div>}
        </div>
        {full && showLatest && <button className="assistant-latest" type="button" onClick={jumpToLatest}>
          <ArrowDown size={15} aria-hidden="true" /> Jump to latest
        </button>}
      </div>}
      {voiceOnly ? <div className="assistant-voice-controls">
        <button type="button" className="assistant-voice-button" onClick={toggleMic} aria-pressed={Boolean(voice.status)}>
          {voice.status ? <Square size={16} aria-hidden="true" /> : <Mic size={18} aria-hidden="true" />}
          {voice.status ? 'End voice conversation' : 'Start voice conversation'}
        </button>
        <small className="assistant-privacy">Voice replies are AI-generated.</small>
      </div> : <div className="assistant-footer">
        {!full && <ShoppingShortcuts page={shortcutPage} user={user} selected={selected} inactive={Boolean(phase)}
          getPage={getPage} run={shortcut} send={(text) => { voice.stop(); send(text); }}
          changeCart={changeCart} checkoutAction={checkoutAction} />}
        <form className="assistant-composer" onSubmit={(event) => {
          event.preventDefault();
          if (!phase) {
            voice.stop();
            send(draft);
          }
        }}>
          <input ref={input} value={draft} maxLength={2000} onChange={(event) => setDraft(event.target.value)}
            placeholder="Ask about eyewear…" aria-label="Message the shopping assistant" />
          <button type="submit" className="assistant-send" aria-label="Send message" disabled={!draft.trim() || Boolean(phase)}>
            <ArrowUp size={21} />
          </button>
        </form>
        {full && <small className="assistant-privacy">OpenAI processes chat messages.</small>}
      </div>}
    </section>
  </div>;
}
