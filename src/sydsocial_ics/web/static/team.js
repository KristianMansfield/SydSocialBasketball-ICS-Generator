// Team page behaviour. Everything here is an enhancement: without JavaScript the
// download still works and the "Email me if the fixture changes" link goes to
// a plain sign-up page.
(function () {
  "use strict";

  const dialog = document.getElementById("alerts-dialog");
  const download = document.getElementById("download-link");

  // After a download starts, ask whether they'd like change alerts.
  if (dialog && download && typeof dialog.showModal === "function") {
    const askStep = dialog.querySelector('[data-step="ask"]');
    const emailStep = dialog.querySelector('[data-step="email"]');
    let declined = false; // after "No thanks", don't ask again on this page view

    const open = () => {
      askStep.hidden = false;
      emailStep.hidden = true;
      dialog.showModal();
    };

    // Let the browser start the download first, then show the prompt.
    download.addEventListener("click", () => {
      if (!declined) setTimeout(open, 300);
    });

    // The plain link opens the same prompt, straight at the email step.
    const alertsLink = document.getElementById("alerts-link");
    if (alertsLink) {
      alertsLink.addEventListener("click", (event) => {
        event.preventDefault();
        open();
        askStep.hidden = true;
        emailStep.hidden = false;
        dialog.querySelector("#email").focus();
      });
    }

    dialog.addEventListener("click", (event) => {
      const action = event.target.closest("[data-action]")?.dataset.action;
      if (action === "yes") {
        askStep.hidden = true;
        emailStep.hidden = false;
        dialog.querySelector("#email").focus();
      } else if (action === "close") {
        declined = true;
        dialog.close();
      } else if (event.target === dialog) {
        declined = true;
        dialog.close(); // click on the backdrop
      }
    });
    dialog.addEventListener("cancel", () => { declined = true; }); // Escape key
  }

  // "Copy" buttons for the calendar URL.
  document.querySelectorAll("[data-copy]").forEach((button) => {
    button.addEventListener("click", async () => {
      const input = document.querySelector(button.dataset.copy);
      try {
        await navigator.clipboard.writeText(input.value);
        button.textContent = "Copied";
      } catch {
        input.select(); // fall back to letting them copy it themselves
      }
    });
  });
})();
