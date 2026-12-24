// verify-site drives installed headless Chrome against an ephemeral loopback-only server.
package main

import (
	"bytes"
	"context"
	"flag"
	"fmt"
	"image"
	_ "image/png"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/evoclock/agent-eval-telemetry/go/internal/canaries"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
func run() error {
	site := flag.String("site", "", "generated site directory")
	evidence := flag.String("evidence", "", "evidence directory (DOM, logs, screenshots)")
	chrome := flag.String("chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "installed Chrome executable")
	flag.Parse()
	if *site == "" || *evidence == "" {
		return fmt.Errorf("--site and --evidence are required")
	}
	if err := os.MkdirAll(filepath.Join(*evidence, "screenshots"), 0755); err != nil {
		return err
	}
	profile, err := os.MkdirTemp(*evidence, "chrome-profile-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(profile)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return err
	}
	server := &http.Server{Handler: http.FileServer(http.Dir(*site)), ReadHeaderTimeout: 5 * time.Second}
	defer server.Close()
	go func() { _ = server.Serve(listener) }()
	for _, page := range []string{"index", "faultline"} {
		url := "http://" + listener.Addr().String() + "/" + page + ".html"
		base := []string{"--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-component-update", "--disable-sync", "--disable-default-apps", "--no-pings", "--user-data-dir=" + profile, "--window-size=1440,2200", "--virtual-time-budget=8000"}
		ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
		cmd := exec.CommandContext(ctx, *chrome, append(base, "--dump-dom", url)...)
		var stderr bytes.Buffer
		cmd.Stderr = &stderr
		dom, err := cmd.Output()
		cancel()
		if e := os.WriteFile(filepath.Join(*evidence, page+"-chrome.log"), stderr.Bytes(), 0600); e != nil {
			return e
		}
		if err != nil {
			return fmt.Errorf("Chrome dump %s: %w", page, err)
		}
		if err = os.WriteFile(filepath.Join(*evidence, page+"-dom.html"), dom, 0600); err != nil {
			return err
		}
		if !bytes.Contains(dom, []byte(`data-js-errors="0"`)) || !bytes.Contains(dom, []byte(`data-charts-ready="true"`)) {
			return fmt.Errorf("%s has JS errors or did not finish (inspect saved DOM)", page)
		}
		if !bytes.Contains(dom, []byte(canaries.GUID)) {
			return fmt.Errorf("%s missing shared canary marker", page)
		}
		ids := []string{"chart-faultline-dumbbell", "chart-faultline-bars"}
		if page == "index" {
			ids = append([]string{"chart-patterns", "chart-routes", "chart-skills", "chart-tools", "chart-beeswarm"}, ids...)
		}
		for _, id := range ids {
			re := regexp.MustCompile(`(?s)<div id="` + regexp.QuoteMeta(id) + `"[^>]*data-chart-state="rendered"[^>]*>.*?</section>`)
			fragment := re.Find(dom)
			if !bytes.Contains(fragment, []byte("<svg")) {
				return fmt.Errorf("%s %s missing rendered SVG", page, id)
			}
			if bytes.Contains(fragment, []byte("stroke-dasharray")) {
				return fmt.Errorf("%s %s has prohibited dashed stroke", page, id)
			}
			if !bytes.Contains(fragment, []byte(`stroke="rgb(227,222,218)"`)) || !bytes.Contains(fragment, []byte(`stroke-width="0.5"`)) {
				return fmt.Errorf("%s %s missing neutral major gridlines", page, id)
			}
			fmt.Printf("%s %s: rendered SVG, no dashed strokes\n", page, id)
		}
		ctx, cancel = context.WithTimeout(context.Background(), 60*time.Second)
		png := filepath.Join(*evidence, "screenshots", page+".png")
		cmd = exec.CommandContext(ctx, *chrome, append(base, "--screenshot="+png, url)...)
		output, err := cmd.CombinedOutput()
		cancel()
		if err != nil {
			return fmt.Errorf("Chrome screenshot %s: %w (%s)", page, err, strings.TrimSpace(string(output)))
		}
		f, err := os.Open(png)
		if err != nil {
			return err
		}
		config, _, err := image.DecodeConfig(f)
		f.Close()
		if err != nil || config.Width != 1440 || config.Height != 2200 {
			return fmt.Errorf("%s screenshot missing or wrong dimensions", page)
		}
		fmt.Printf("%s screenshot: 1440x2200 PNG; JS errors=0\n", page)
	}
	return nil
}
