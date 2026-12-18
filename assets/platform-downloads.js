(function () {
  const ua = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.userAgent || navigator.platform || "").toLowerCase();
  const osParam = new URLSearchParams(window.location.search).get("os");
  const isAndroid = osParam ? osParam === "android" : ua.includes("android");
  const isLinux = osParam ? osParam === "linux" : (!isAndroid && ua.includes("linux"));
  const isMac = osParam ? osParam === "mac" : (!isAndroid && !isLinux && (ua.includes("mac") || ua.includes("darwin")));

  let macArch = "arm64";
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl") || c.getContext("experimental-webgl");
    const dbg = gl && gl.getExtension("WEBGL_debug_renderer_info");
    const ren = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "") : "";
    if (/intel/i.test(ren) && !/apple/i.test(ren)) macArch = "x64";
  } catch {}

  const OTHER_SUMMARY = {
    en: "Other platforms install notes",
    fr: "Instructions d'installation (autres plateformes)",
    de: "Installationshinweise (andere Plattformen)",
    es: "Instrucciones de instalación (otras plataformas)",
    it: "Istruzioni di installazione (altre piattaforme)",
    pt: "Instruções de instalação (outras plataformas)",
    nl: "Installatie-instructies (andere platforms)",
    pl: "Instrukcja instalacji (inne platformy)",
    ru: "Инструкция по установке (другие ОС)",
    uk: "Інструкція зі встановлення (інші ОС)",
    tr: "Kurulum talimatları (diğer platformlar)",
    ja: "他プラットフォームのインストール手順",
    ko: "다른 플랫폼 설치 안내",
    "zh-Hans": "其他平台安装说明",
    "zh-Hant": "其他平台安裝說明",
    hi: "अन्य प्लेटफ़ॉर्म इंस्टॉल निर्देश",
    id: "Petunjuk instalasi (platform lain)",
    th: "คำแนะนำการติดตั้ง (แพลตฟอร์มอื่น)",
    vi: "Hướng dẫn cài đặt (nền tảng khác)"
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
    const allIds = ["btn-win", "btn-linux-deb", "btn-linux-tar", "btn-mac-arm64", "btn-mac-x64", "btn-android", "btn-android-soon"];
    const visibleIds =
      plat === "android" ? ["btn-android", "btn-android-soon"] :
      plat === "linux" ? ["btn-linux-deb", "btn-linux-tar"] :
      plat === "mac" ? (macArch === "x64" ? ["btn-mac-x64", "btn-mac-arm64"] : ["btn-mac-arm64", "btn-mac-x64"]) :
      ["btn-win"];

    allIds.forEach((id, idx) => {
      const el = document.getElementById(id);
      if (!el) return;
      const show = visibleIds.includes(id);
      el.style.display = show ? "inline-flex" : "none";
      if (show && !el.classList.contains("btn-soon")) {
        const isFirst = visibleIds.indexOf(id) === 0;
        el.classList.remove(accentClass, secondaryClass);
        el.classList.add(isFirst ? accentClass : secondaryClass);
      }
    });

    // Reorder Mac buttons if x64 detected
    if (plat === "mac" && macArch === "x64") {
      const arm = document.getElementById("btn-mac-arm64");
      const x64 = document.getElementById("btn-mac-x64");
      if (arm && x64 && arm.parentNode === x64.parentNode) {
        arm.parentNode.insertBefore(x64, arm);
      }
    }

    // Build compact #otherFormats line
    const otherEl = document.getElementById("otherFormats");
    if (otherEl) {
      const links = [];
      allIds.forEach(id => {
        if (visibleIds.includes(id)) return;
        const el = document.getElementById(id);
        if (!el) return;
        const label = (el.textContent || "").replace(/^[⬇⏳]\s*/, "").trim();
        if (!label) return;
        if (el.tagName === "A" && el.getAttribute("href")) {
          links.push(`<a href="${el.getAttribute("href")}">${label}</a>`);
        } else {
          links.push(`<span>${label}</span>`);
        }
      });
      const prefix = dict.otherPrefix || (code === "fr" ? "Autres formats :" : "Other formats:");
      otherEl.innerHTML = links.length ? `${prefix} ${links.join(" · ")}` : "";
    }

    // Option A: 1-line OS note + collapsed <details> for other platforms
    const noteWrap = document.getElementById("osNoteWrap");
    if (noteWrap) {
      const rawHtml = dict.stepNote || noteWrap.getAttribute("data-default-note") || "";
      const parts = rawHtml.split(/<br\s*\/?>/i).map(s => s.trim()).filter(Boolean);
      const activeLines = [];
      const otherLines = [];
      parts.forEach(p => {
        if (matchLinePlatform(p) === plat) activeLines.push(p);
        else otherLines.push(p);
      });
      if (!activeLines.length && parts.length) activeLines.push(parts[0]);
      const summaryText = OTHER_SUMMARY[code] || OTHER_SUMMARY.en;
      noteWrap.innerHTML =
        `<p class="os-note-line">${activeLines.join("<br />")}</p>` +
        (otherLines.length
          ? `<details class="os-note-more"><summary>${summaryText}</summary><div class="step-note">${otherLines.join("<br />")}</div></details>`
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
