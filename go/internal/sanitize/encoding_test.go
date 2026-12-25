package sanitize

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestJSONEncodingPreservesHTMLSafetyAndOrdering(t *testing.T) {
	s, err := New("")
	if err != nil {
		t.Fatal(err)
	}
	value := map[string]any{"z": "</script><script>&\u2028\u2029", "a": []any{100.0, 1.25, true, nil}}
	got, err := s.JSON(value)
	if err != nil {
		t.Fatal(err)
	}
	want, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, want) {
		t.Fatalf("JSON bytes differ: %s != %s", got, want)
	}
	if strings.Contains(string(got), "</script>") || strings.ContainsAny(string(got), "<>&\u2028\u2029") {
		t.Fatal("unsafe embedded JSON")
	}
}
