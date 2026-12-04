// Valor esperado EXACTO de Casino Hold'em con la estrategia óptima (sin simulación: se recorren TODOS los casos).
// Implementación INDEPENDIENTE de la aplicación (otro lenguaje y otro evaluador).
//
// Método: para cada uno de los tableros de 5 cartas distintos salvo permutación de palos (con su multiplicidad) se
// evalúan las 1081 manos posibles de 2 cartas y se enfrentan jugador contra crupier. Cada resultado se acumula en la
// situación de decisión (mano del jugador + flop, también salvo palos). En cada situación se iguala solo si el valor
// esperado de igualar supera el de retirarse (-1 ante).
//
// Uso:  go run main.go   (Go 1.22 o posterior; no usa dependencias)
package main

import (
	"fmt"
	"math/bits"
	"runtime"
	"sort"
	"sync"
)

var perms [24][4]int

func init() {
	n := 0
	for a := 0; a < 4; a++ {
		for b := 0; b < 4; b++ {
			for c := 0; c < 4; c++ {
				for d := 0; d < 4; d++ {
					if a != b && a != c && a != d && b != c && b != d && c != d {
						perms[n] = [4]int{a, b, c, d}
						n++
					}
				}
			}
		}
	}
}

// carta = palo*13 + rango (0 = dos, 12 = As); un conjunto de cartas es una máscara de 52 bits
func permute(m uint64, p *[4]int) uint64 {
	var out uint64
	for s := 0; s < 4; s++ {
		out |= ((m >> (13 * s)) & 0x1fff) << (13 * p[s])
	}
	return out
}

func straightHigh(r uint16) int {
	for h := 12; h >= 4; h-- {
		need := uint16(0x1f) << (h - 4)
		if r&need == need {
			return h
		}
	}
	if r&0x100f == 0x100f { // A-2-3-4-5
		return 3
	}
	return -1
}

func top(r uint16, n int) uint32 {
	var v uint32
	for i := 0; i < n; i++ {
		h := 15 - bits.LeadingZeros16(r)
		v = v<<4 | uint32(h)
		r &^= 1 << h
	}
	return v
}

// puntuación de la mejor mano de 5 entre 7 cartas: categoría en los bits altos y desempates debajo
func eval(m uint64) uint32 {
	var s [4]uint16
	for i := range s {
		s[i] = uint16(m>>(13*i)) & 0x1fff
	}
	all := s[0] | s[1] | s[2] | s[3]
	flush := uint16(0)
	for _, x := range s {
		if bits.OnesCount16(x) >= 5 {
			flush = x
		}
	}
	if flush != 0 {
		if h := straightHigh(flush); h >= 0 {
			return 8<<24 | uint32(h)
		}
	}
	quads := s[0] & s[1] & s[2] & s[3]
	atLeast3 := (s[0] & s[1] & s[2]) | (s[0] & s[1] & s[3]) | (s[0] & s[2] & s[3]) | (s[1] & s[2] & s[3])
	atLeast2 := (s[0] & s[1]) | (s[0] & s[2]) | (s[0] & s[3]) | (s[1] & s[2]) | (s[1] & s[3]) | (s[2] & s[3])
	if quads != 0 {
		q := top(quads, 1)
		return 7<<24 | q<<4 | top(all&^(1<<q), 1)
	}
	if atLeast3 != 0 {
		t := top(atLeast3, 1)
		rest := atLeast2 &^ (1 << t)
		if rest != 0 {
			return 6<<24 | t<<4 | top(rest, 1)
		}
	}
	if flush != 0 {
		return 5<<24 | top(flush, 5)
	}
	if h := straightHigh(all); h >= 0 {
		return 4<<24 | uint32(h)
	}
	if atLeast3 != 0 {
		t := top(atLeast3, 1)
		return 3<<24 | t<<8 | top(all&^(1<<t), 2)
	}
	if bits.OnesCount16(atLeast2) >= 2 {
		p := top(atLeast2, 2)
		a, b := p>>4, p&15
		return 2<<24 | p<<4 | top(all&^(1<<a)&^(1<<b), 1)
	}
	if atLeast2 != 0 {
		a := top(atLeast2, 1)
		return 1<<24 | a<<12 | top(all&^(1<<a), 3)
	}
	return top(all, 5)
}

func anteOdds(v uint32) int64 {
	switch v >> 24 {
	case 8:
		if v&15 == 12 {
			return 100
		}
		return 20
	case 7:
		return 10
	case 6:
		return 3
	case 5:
		return 2
	}
	return 1
}

// pareja de 4 (rango 2) o mejor
func qualifies(v uint32) bool {
	c := v >> 24
	return c > 1 || (c == 1 && (v>>12)&15 >= 2)
}

type key struct{ hole, flop uint64 }

func canon(hole, flop uint64) key {
	best := key{^uint64(0), ^uint64(0)}
	for i := range perms {
		k := key{permute(hole, &perms[i]), permute(flop, &perms[i])}
		if k.hole < best.hole || (k.hole == best.hole && k.flop < best.flop) {
			best = k
		}
	}
	return best
}

type acc struct{ net, weight int64 } // net: suma de ganancias netas (en antes) al igualar

func main() {
	// tableros distintos salvo palos, con su multiplicidad
	boards := map[uint64]int64{}
	var cards [5]int
	var rec func(start, depth int, m uint64)
	rec = func(start, depth int, m uint64) {
		if depth == 5 {
			min := ^uint64(0)
			for i := range perms {
				if x := permute(m, &perms[i]); x < min {
					min = x
				}
			}
			boards[min]++
			return
		}
		for c := start; c < 52; c++ {
			cards[depth] = c
			rec(c+1, depth+1, m|1<<c)
		}
	}
	rec(0, 0, 0)
	list := make([]uint64, 0, len(boards))
	for b := range boards {
		list = append(list, b)
	}
	sort.Slice(list, func(i, j int) bool { return list[i] < list[j] })

	workers := runtime.NumCPU()
	results := make([]map[key]acc, workers)
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			local := map[key]acc{}
			hands := make([]uint64, 0, 1081)
			scores := make([]uint32, 0, 1081)
			quals := make([]bool, 0, 1081)
			for i := w; i < len(list); i += workers {
				board := list[i]
				weight := boards[board]
				hands, scores, quals = hands[:0], scores[:0], quals[:0]
				for a := 0; a < 52; a++ {
					if board&(1<<a) != 0 {
						continue
					}
					for b := a + 1; b < 52; b++ {
						if board&(1<<b) != 0 {
							continue
						}
						h := uint64(1)<<a | uint64(1)<<b
						v := eval(board | h)
						hands, scores, quals = append(hands, h), append(scores, v), append(quals, qualifies(v))
					}
				}
				var bc []int
				for x := board; x != 0; x &= x - 1 {
					bc = append(bc, bits.TrailingZeros64(x))
				}
				for p, hole := range hands {
					mine, odds := scores[p], anteOdds(scores[p])
					var net, count int64
					for d, other := range hands {
						if other&hole != 0 {
							continue
						}
						count++
						switch {
						case !quals[d]:
							net += odds
						case mine > scores[d]:
							net += odds + 2
						case mine < scores[d]:
							net -= 3
						}
					}
					for x := 0; x < 5; x++ {
						for y := x + 1; y < 5; y++ {
							for z := y + 1; z < 5; z++ {
								flop := uint64(1)<<bc[x] | uint64(1)<<bc[y] | uint64(1)<<bc[z]
								k := canon(hole, flop)
								v := local[k]
								v.net += net * weight
								v.weight += count * weight
								local[k] = v
							}
						}
					}
				}
			}
			results[w] = local
		}(w)
	}
	wg.Wait()
	total := results[0]
	for _, m := range results[1:] {
		for k, v := range m {
			t := total[k]
			t.net += v.net
			t.weight += v.weight
			total[k] = t
		}
	}
	// cada situación pesa en proporción a las veces que puede salir
	var value, calls, weight, always int64
	for _, v := range total {
		weight += v.weight
		always += v.net
		if v.net > -v.weight { // igualar vale más que perder el ante
			value += v.net
			calls += v.weight
		} else {
			value -= v.weight
		}
	}
	edge := -float64(value) / float64(weight)
	callRate := float64(calls) / float64(weight)
	wagered := 1 + 2*callRate
	fmt.Printf("tableros distintos: %d   situaciones de decision distintas: %d\n", len(list), len(total))
	fmt.Printf("casos totales: %d (esperado C(52,2)*C(50,3)*C(47,2)*C(45,2) = %d)\n", weight, int64(1326)*19600*1081*990)
	fmt.Printf("suma neta exacta (en antes): %d / %d\n", value, weight)
	fmt.Printf("ventaja de la casa sobre el ante: %.6f %%\n", edge*100)
	fmt.Printf("frecuencia de igualar: %.6f %%\n", callRate*100)
	fmt.Printf("apuesta media (en antes): %.6f\n", wagered)
	fmt.Printf("retorno sobre el total apostado (RTP): %.6f %%\n", (1-edge/wagered)*100)
	// referencia para la simulación: igualar SIEMPRE (no necesita estrategia)
	fmt.Printf("igualando siempre: valor esperado %.9f antes (suma %d); RTP sobre lo apostado %.6f %%\n",
		float64(always)/float64(weight), always, (1+float64(always)/float64(weight)/3)*100)
}
