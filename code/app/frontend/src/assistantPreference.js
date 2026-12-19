import { readTab } from './tabState';

const MODES = ['full', 'compact', 'voice'];
const GUEST_MODE = 'shop-guest-assistant-mode';

export function defaultAssistantMode(user) {
  if (user) return MODES.includes(user.assistant_mode) ? user.assistant_mode : 'full';
  let mode;
  try {
    mode = localStorage.getItem(GUEST_MODE);
  } catch {
    // The assistant still works with browser storage disabled.
  }
  mode ??= readTab('shop-assistant-mode', null);
  return MODES.includes(mode) ? mode : 'full';
}

export function saveGuestAssistantMode(mode) {
  try {
    localStorage.setItem(GUEST_MODE, mode);
  } catch {
    // Keep the selection in memory for the current visit.
  }
}
