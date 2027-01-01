// 網站問「能不能播 AV1」時一律回答不能，它就會改給 VP9、HEVC 或 H.264。
(() => {
  const av1 = (type) => /av01|av1/i.test(String(type));
  for (const source of [globalThis.MediaSource, globalThis.ManagedMediaSource]) {
    if (!source) continue;
    const ask = source.isTypeSupported;
    source.isTypeSupported = function (type) { return !av1(type) && ask.call(this, type); };
  }
  const play = HTMLMediaElement.prototype.canPlayType;
  HTMLMediaElement.prototype.canPlayType = function (type) { return av1(type) ? '' : play.call(this, type); };
  // 只有安全的網頁（https）才有這一項
  if (globalThis.MediaCapabilities) {
    const info = MediaCapabilities.prototype.decodingInfo;
    MediaCapabilities.prototype.decodingInfo = function (config) {
      if (av1(config?.video?.contentType)) return Promise.resolve({ supported: false, smooth: false, powerEfficient: false, configuration: config });
      return info.call(this, config);
    };
  }
})();
