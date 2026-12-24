package assets

import (
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"fmt"
)

//go:embed flockmate_palette.json
var paletteJSON []byte

const PaletteSHA256 = "67eaa633bb0cca1070bb0c24bd0847503574ade88daf56c9188da57067fc3db5"

type PaletteData struct {
	Order   []string `json:"order"`
	Light50 map[string]string
	Light   map[string]string
}

func Palette() (PaletteData, error) {
	return decodePalette(paletteJSON)
}
func decodePalette(b []byte) (PaletteData, error) {
	var out PaletteData
	hash := sha256.Sum256(b)
	if hex.EncodeToString(hash[:]) != PaletteSHA256 {
		return out, fmt.Errorf("vendored flockmate palette SHA-256 mismatch; refusing to render")
	}
	var raw struct {
		Order []string `json:"order"`
		Sets  struct {
			Light50 map[string]string `json:"light50"`
		} `json:"sets"`
		Chrome struct {
			Light map[string]string `json:"light"`
		} `json:"chrome"`
	}
	if err := json.Unmarshal(b, &raw); err != nil {
		return out, err
	}
	out.Order = raw.Order
	out.Light50 = raw.Sets.Light50
	out.Light = raw.Chrome.Light
	return out, nil
}
