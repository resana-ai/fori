export const THEME_COOKIE = "resana_theme";

/**
 * Inline script for <head>: applies the saved theme before first paint (no flash of the wrong theme).
 * The server already renders data-theme for explicit choices; this resolves "system".
 */
export const themeScript = `(function(){try{var m=document.cookie.match(/(?:^|; )${THEME_COOKIE}=(light|dark|system)/);var p=m?m[1]:"dark";var d=p==="dark"||(p==="system"&&matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.dataset.theme=d?"dark":"light";}catch(e){}})();`;
