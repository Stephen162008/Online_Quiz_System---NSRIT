document.addEventListener("DOMContentLoaded", () => {
  const timer = document.getElementById("timer");
  const form = document.getElementById("quizForm");
  if (!timer || !form) return;

  const endTime = new Date(timer.dataset.endTime).getTime();

  const tick = () => {
    const remaining = Math.max(0, Math.floor((endTime - Date.now()) / 1000));
    const minutes = String(Math.floor(remaining / 60)).padStart(2, "0");
    const seconds = String(remaining % 60).padStart(2, "0");
    timer.textContent = `${minutes}:${seconds}`;
    if (remaining <= 0) {
      timer.style.color = "#ff6b6b";
      clearInterval(interval);
      form.submit();
    }
  };

  tick();
  const interval = setInterval(tick, 1000);
});
