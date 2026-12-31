(function () {
  const ua = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.userAgent || navigator.platform || "").toLowerCase();
  const osParam = new URLSearchParams(window.location.search).get("os");
  const isAndroid = osParam ? osParam === "android" : ua.includes("android");
  const isIOS = osParam ? osParam === "ios" : /iphone|ipad|ipod/.test(ua);
  const isLinux = osParam ? osParam === "linux" : (!isAndroid && !isIOS && ua.includes("linux"));
  const isMac = osParam ? osParam === "mac" : (!isAndroid && !isIOS && !isLinux && (ua.includes("mac") || ua.includes("darwin")));

  let macArch = "arm64";
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl") || c.getContext("experimental-webgl");
    const dbg = gl && gl.getExtension("WEBGL_debug_renderer_info");
    const ren = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "") : "";
    if (/intel/i.test(ren) && !/apple/i.test(ren)) macArch = "x64";
  } catch {}

  const OTHER_SUMMARY = {
    en: "Other platforms & install notes",
    fr: "Autres plateformes & instructions",
    de: "Andere Plattformen & Hinweise",
    es: "Otras plataformas e instrucciones",
    it: "Altre piattaforme e istruzioni",
    pt: "Outras plataformas e instruções",
    nl: "Andere platforms & instructies",
    pl: "Inne platformy i instrukcje",
    ru: "Другие платформы и инструкции",
    uk: "Інші платформи та інструкції",
    tr: "Diğer platformlar ve kurulum notları",
    ja: "他のプラットフォームとインストール手順",
    ko: "다른 플랫폼 및 설치 안내",
    "zh-Hans": "其他平台与安装说明",
    "zh-Hant": "其他平台與安裝說明",
    hi: "अन्य प्लेटफ़ॉर्म और इंस्टॉल निर्देश",
    id: "Platform lain & petunjuk instalasi",
    th: "แพลตฟอร์มอื่นและคำแนะนำการติดตั้ง",
    vi: "Nền tảng khác & hướng dẫn cài đặt"
  };

  function getPlatform(allowAndroid) {
    if (allowAndroid && isAndroid) return "android";
    if (isLinux) return "linux";
    if (isMac) return "mac";
    return "win";
  }

  function matchLinePlatform(lineHtml) {
    const plain = lineHtml.replace(/<[^>]+>/g, "").toLowerCase();
    if (/android/.test(plain)) return "android";
    if (/windows|smartscreen|\.exe/.test(plain)) return "win";
    if (/linux|\.deb|\.tar\.gz/.test(plain)) return "linux";
    if (/macos|\.dmg|applications/.test(plain)) return "mac";
    return "other";
  }

  function renderAppPage(opts) {
    const {
      accentClass = "btn-teal",
      secondaryClass = "btn-outline",
      allowAndroid = true,
      dict = {},
      code = "en"
    } = opts || {};

    const plat = getPlatform(allowAndroid);
    const hasWinStore = !!document.getElementById("btn-win-store");
    const androidEl = document.getElementById("btn-android");
    const hasLiveAndroid = !!(androidEl && androidEl.tagName === "A" && /^https?:/i.test(androidEl.getAttribute("href") || ""));
    const allIds = ["btn-win-store", "btn-win", "btn-linux-deb", "btn-linux-tar", "btn-mac-arm64", "btn-mac-x64", "btn-mac-soon", "btn-android", "btn-android-soon"];
    const visibleIds =
      plat === "android" ? ["btn-android", "btn-android-soon"] :
      plat === "linux" ? ["btn-linux-deb", "btn-linux-tar"] :
      plat === "mac" ? (macArch === "x64" ? ["btn-mac-x64", "btn-mac-arm64", "btn-mac-soon"] : ["btn-mac-arm64", "btn-mac-x64", "btn-mac-soon"]) :
      (hasWinStore ? ["btn-win-store", "btn-win"] : ["btn-win"]);
    if (plat !== "android" && hasLiveAndroid) visibleIds.push("btn-android");

    allIds.forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      const show = visibleIds.includes(id);
      el.style.display = show ? "inline-flex" : "none";
      if (show) {
        if (el.classList.contains("btn-soon")) {
          el.style.background = "var(--elevated)";
          el.style.border = "1px dashed #B84A27";
          el.style.color = "var(--text)";
          el.style.opacity = "1";
        } else if (!el.classList.contains("btn-play")) {
          const isFirst = visibleIds.indexOf(id) === 0;
          el.classList.remove(accentClass, secondaryClass);
          el.classList.add(isFirst ? accentClass : secondaryClass);
        }
      }
    });

    if (plat === "mac" && macArch === "x64") {
      const arm = document.getElementById("btn-mac-arm64");
      const x64 = document.getElementById("btn-mac-x64");
      if (arm && x64 && arm.parentNode === x64.parentNode) {
        arm.parentNode.insertBefore(x64, arm);
      }
    }

    const links = [];
    allIds.forEach(id => {
      if (visibleIds.includes(id) || id === "btn-android-soon") return;
      const el = document.getElementById(id);
      if (!el) return;
      const label = (el.textContent || "").replace(/^[⬇⏳]\s*/, "").trim();
      if (!label || el.tagName !== "A" || !el.getAttribute("href")) return;
      const ext = el.getAttribute("target") === "_blank" ? ' target="_blank" rel="noopener"' : "";
      links.push(`<a href="${el.getAttribute("href")}"${ext}>${label}</a>`);
    });

    const otherEl = document.getElementById("otherFormats");
    if (otherEl) otherEl.style.display = "none";

    const prefix = dict.otherPrefix || (code === "fr" ? "Autres formats :" : "Other formats:");
    const linksLine = links.length ? `<div class="other-formats" style="margin:0 0 8px;display:block;line-height:1.6">${prefix} ${links.join(" · ")}</div>` : "";

    const noteWrap = document.getElementById("osNoteWrap");
    if (noteWrap) {
      const rawHtml = dict.stepNote || noteWrap.getAttribute("data-default-note") || "";
      const parts = rawHtml.split(/<br\s*\/?>/i).map(s => s.trim()).filter(Boolean);
      const activeLines = [];
      const otherLines = [];
      parts.forEach(p => {
        const linePlat = matchLinePlatform(p);
        if (linePlat === plat) activeLines.push(p);
        else if (!(hasLiveAndroid && linePlat === "android")) otherLines.push(p);
      });
      const showingSoon = (plat === "android" || plat === "mac") && visibleIds.some(id => {
        const el = document.getElementById(id);
        return el && el.classList.contains("btn-soon");
      });
      if (!showingSoon && !activeLines.length && parts.length) activeLines.push(parts[0]);
      const summaryText = OTHER_SUMMARY[code] || OTHER_SUMMARY.en;
      const hasMore = links.length > 0 || otherLines.length > 0;
      const activeHtml = (!showingSoon && activeLines.length)
        ? `<p class="os-note-line">${activeLines.join("<br />")}</p>`
        : "";
      noteWrap.innerHTML =
        activeHtml +
        (hasMore
          ? `<details class="os-note-more"><summary>${summaryText}</summary><div class="step-note">${linksLine}${otherLines.join("<br />")}</div></details>`
          : "");
    }
  }

  window.IAPlatformDownloads = {
    getPlatform,
    renderAppPage,
    initAsyncArch(cb) {
      if (isMac && navigator.userAgentData && navigator.userAgentData.getHighEntropyValues) {
        navigator.userAgentData.getHighEntropyValues(["architecture"]).then(v => {
          if (v && v.architecture === "x86") macArch = "x64";
          else if (v && v.architecture === "arm") macArch = "arm64";
          if (typeof cb === "function") cb();
        }).catch(() => {});
      }
    }
  };
})();
