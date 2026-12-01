/*
 * Camera QR scanner for the staff pickup page (/dashboard/pickup/), Phase 15.
 *
 * Loaded only on that page, after @zxing/browser (static/vendor/zxing/).
 * It never checks a code itself: a scan puts the text in the existing
 * "Pickup code" field and submits the existing form, so every scanned code
 * goes through the same server check (check_pickup_code()) as a typed one.
 *
 * - The browser asks for the camera only when "Start camera" is pressed.
 * - After a QR code is read, further reads are ignored and the camera is
 *   stopped until the check has finished, so one scan submits once.
 * - "Stop camera", or leaving the page, releases the camera.
 * - Any camera problem is explained in #scanner-status; the typed field
 *   always keeps working.
 * Without JavaScript the scanner card stays hidden and the typed form works.
 */
(function () {
  "use strict";

  var card = document.getElementById("scanner");
  var form = document.getElementById("pickup-form");
  var field = document.getElementById("id_code");
  if (!card || !form || !field) return;

  var startButton = document.getElementById("scanner-start");
  var stopButton = document.getElementById("scanner-stop");
  var video = document.getElementById("scanner-video");
  var status = document.getElementById("scanner-status");

  var TYPE_INSTEAD = " Type the code in the Pickup code box instead.";
  var MESSAGES = {
    ready: "Press Start camera, then hold the customer's QR code up to the camera.",
    asking: "Starting the camera… If the browser asks, allow the camera.",
    on: "Camera on. Hold the customer's QR code up to the camera.",
    off: "Camera off.",
    read: "QR code read. Checking it…",
    next: "Camera off. Press Start camera to scan the next code.",
    insecure:
      "The camera only works on a secure page (HTTPS) or at localhost, and this page is neither." +
      TYPE_INSTEAD,
    unsupported: "This browser can't use a camera on this page." + TYPE_INSTEAD,
    noLibrary: "The camera scanner couldn't load." + TYPE_INSTEAD,
    denied:
      "Camera permission was denied, so the scanner can't start." +
      TYPE_INSTEAD +
      " To use the camera, allow it in the browser's site settings and press Start camera again.",
    noCamera: "No camera was found." + TYPE_INSTEAD,
    busy:
      "The camera couldn't start. Another app may be using it." +
      TYPE_INSTEAD +
      " Or close the other app and press Start camera again.",
    failed: "The camera couldn't start." + TYPE_INSTEAD,
  };

  function say(key) {
    status.textContent = MESSAGES[key];
  }

  function messageFor(error) {
    switch (error && error.name) {
      case "NotAllowedError":
      case "PermissionDeniedError":
      case "SecurityError":
        return "denied";
      case "NotFoundError":
      case "DevicesNotFoundError":
      case "OverconstrainedError":
        return "noCamera";
      case "NotReadableError":
      case "TrackStartError":
      case "AbortError":
        return "busy";
      default:
        return "failed";
    }
  }

  // The card is shown only now that JavaScript is running.
  card.hidden = false;

  if (window.isSecureContext === false) {
    startButton.hidden = true;
    say("insecure");
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    startButton.hidden = true;
    say("unsupported");
    return;
  }
  if (typeof window.ZXingBrowser === "undefined") {
    startButton.hidden = true;
    say("noLibrary");
    return;
  }

  var reader = new window.ZXingBrowser.BrowserQRCodeReader(undefined, {
    delayBetweenScanAttempts: 150,
  });
  var controls = null; // set while the camera is on
  var starting = false; // waiting for the camera (or the permission prompt)
  var checking = false; // a scanned code has been submitted and isn't answered yet
  var leaving = false; // the page is being left

  function setBusy(busy) {
    // aria-disabled, not disabled: a disabled button would lose keyboard focus.
    if (busy) startButton.setAttribute("aria-disabled", "true");
    else startButton.removeAttribute("aria-disabled");
  }

  function showCamera(on) {
    video.hidden = !on;
    startButton.hidden = on;
    stopButton.hidden = !on;
  }

  // Release the camera. Moves keyboard focus to Start if Stop had it.
  function stopCamera() {
    var stopHadFocus = document.activeElement === stopButton;
    if (controls) {
      controls.stop(); // stops the video tracks: the camera light goes off
      controls = null;
    }
    showCamera(false);
    if (stopHadFocus) startButton.focus();
  }

  function onScan(result) {
    if (!result || checking || !controls) return; // one read per scan
    checking = true;
    setBusy(true);
    stopCamera();
    field.value = result.getText().trim();
    say("read");
    // The same form as typing: htmx posts it (or, without htmx, the page
    // submits normally) and the server checks the code.
    form.requestSubmit();
  }

  function start() {
    if (controls || starting || checking) return;
    starting = true;
    setBusy(true);
    say("asking");
    reader
      .decodeFromConstraints(
        { audio: false, video: { facingMode: { ideal: "environment" } } },
        video,
        onScan
      )
      .then(function (newControls) {
        controls = newControls;
        if (leaving) {
          stopCamera();
          return;
        }
        showCamera(true);
        stopButton.focus();
        say("on");
      })
      .catch(function (error) {
        stopCamera();
        say(messageFor(error));
      })
      .then(function () {
        starting = false;
        setBusy(checking);
      });
  }

  startButton.addEventListener("click", start);
  stopButton.addEventListener("click", function () {
    stopCamera();
    say("off");
  });

  // The check of a scanned code has finished (whatever its answer).
  document.body.addEventListener("htmx:afterRequest", function (event) {
    if (!checking || event.detail.elt !== form) return;
    checking = false;
    setBusy(false);
    say("next");
  });

  // Leaving the page (or it going into the back/forward cache) releases the camera.
  window.addEventListener("pagehide", function () {
    leaving = true;
    stopCamera();
  });
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    leaving = false;
    checking = false;
    setBusy(false);
    say("ready");
  });

  say("ready");
})();
