// Tracer starter (forge-game, "Tracer build"): the title card, the HUD (targets left, time) and the result card, in
// TextMeshPro with the game's own font asset (the tracer scene step makes it from the style's font). Text is set only
// when what it shows changes, never every frame. The shippable game replaces this with its menus and HUD.
using TMPro;
using UnityEngine;

namespace __PROJECT__.Tracer
{
    public class TracerHud : MonoBehaviour
    {
        [SerializeField] GameObject titleCard, hud, resultCard, pauseCard;
        [SerializeField] TMP_Text title, prompt, targets, timer, result, resultPrompt;
        [SerializeField] string wonText = "CLEAR", lostText = "TIME UP";

        int shownLeft = -1, shownTotal = -1, shownSeconds = -1;

        public void ShowTitle(string gameTitle, string controls)
        {
            Show(titleCard);
            title.text = gameTitle;
            prompt.text = controls;
        }

        public void ShowPlay(int broken, int total, float secondsLeft)
        {
            if (!hud.activeSelf) Show(hud);
            if (broken != shownLeft || total != shownTotal)
            {
                shownLeft = broken;
                shownTotal = total;
                targets.text = $"{broken} / {total}";
            }
            var s = Mathf.Max(0, Mathf.CeilToInt(secondsLeft));
            if (s != shownSeconds)
            {
                shownSeconds = s;
                timer.text = $"{s / 60}:{s % 60:00}";
            }
        }

        public void ShowResult(bool won, string line)
        {
            Show(resultCard);
            hud.SetActive(true);
            result.text = won ? wonText : lostText;
            resultPrompt.text = line;
        }

        public void ShowPause(bool on)
        {
            if (pauseCard != null) pauseCard.SetActive(on);
        }

        void Show(GameObject card)
        {
            titleCard.SetActive(card == titleCard);
            hud.SetActive(card == hud);
            resultCard.SetActive(card == resultCard);
        }
    }
}
