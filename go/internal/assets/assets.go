package assets

import (
	"crypto/sha512"
	"embed"
	"encoding/base64"
	"fmt"
)

//go:embed lets-plot.min.js LETS-PLOT-LICENSE
var FS embed.FS

const SRI = "sha384-Jo5YmiZ468N0YGCSwNLMqtumo+PgtXiIum6wAThh2XSqbxQPuO4SiGpjVBIWKUWO"

func Script() ([]byte, error) {
	b, err := FS.ReadFile("lets-plot.min.js")
	if err != nil {
		return nil, err
	}
	sum := sha512.Sum384(b)
	if "sha384-"+base64.StdEncoding.EncodeToString(sum[:]) != SRI {
		return nil, fmt.Errorf("vendored Lets-Plot 4.11.0 integrity mismatch")
	}
	return b, nil
}
