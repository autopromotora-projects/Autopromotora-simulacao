// Dados do dispositivo em que o cliente aceitou o termo (exigidos pela autorização do consentimento CLT).
// ponytail: detecção simples pelo userAgent; trocar por uma lib de UA se o parceiro exigir modelo exato.
export function deviceInfo(ua = navigator.userAgent) {
  const type = /iPad|Tablet/i.test(ua) ? "tablet" : /Mobi|Android/i.test(ua) ? "mobile" : "desktop";
  const os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad|iOS/.test(ua) ? "iOS"
    : /Mac OS/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : "Desconhecido";
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome"
    : /Safari\//.test(ua) ? "Safari" : "Navegador";
  return { os, model: browser, name: `${browser} em ${os}`, type } as const;
}
