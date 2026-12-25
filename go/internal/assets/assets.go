package assets

import (
	"crypto/sha512"
	"embed"
	"encoding/base64"
	"fmt"
)

//go:embed lets-plot.min.js LETS-PLOT-LICENSE mermaid.min.js MERMAID-LICENSE hummingbird-sentoku.png flockmate-logo.svg
var FS embed.FS

const MermaidSRI = "sha384-rbtjAdnIQE/aQJGEgXrVUlMibdfTSa4PQju4HDhN3sR2PmaKFzhEafuePsl9H/9I"

func Mermaid() ([]byte, error) {
	b, err := FS.ReadFile("mermaid.min.js")
	if err != nil {
		return nil, err
	}
	sum := sha512.Sum384(b)
	if "sha384-"+base64.StdEncoding.EncodeToString(sum[:]) != MermaidSRI {
		return nil, fmt.Errorf("vendored Mermaid 11.4.1 integrity mismatch")
	}
	return b, nil
}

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
