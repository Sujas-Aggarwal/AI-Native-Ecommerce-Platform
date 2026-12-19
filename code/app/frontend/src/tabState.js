import { useEffect, useState } from 'react';

export function readTab(key, fallback) {
  try {
    return JSON.parse(sessionStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

export function writeTab(key, value) {
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Browsing and shopping still work when storage is unavailable.
  }
}

export function removeTab(key) {
  try {
    sessionStorage.removeItem(key);
  } catch {
    // There is no stored state to clear.
  }
}

const unchanged = (value) => value;

export function useTabState(key, fallback, serialize = unchanged) {
  const [value, setValue] = useState(() => readTab(key, fallback));
  useEffect(() => { writeTab(key, serialize(value)); }, [key, value, serialize]);
  return [value, setValue];
}
