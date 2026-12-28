import { describe, expect, it } from 'vitest'

import {
  ageOn, clock, day, DASH, height, int, isIsoDay, longDay, num, ordinal, pct, prob, record, seasonLabel, signed, today,
  votes, weight,
} from './format'

describe('números', () => {
  it('un dato que no existe es una raya, nunca un cero', () => {
    for (const f of [num, int, pct, prob, signed, clock, ordinal, height, weight, votes]) expect(f(null)).toBe(DASH)
    expect(num(Number.NaN)).toBe(DASH)
    expect(record(null, 9)).toBe(DASH)
  })

  it('formato español', () => {
    expect(num(30.06)).toBe('30,1')
    expect([num(-0), num(-0.04), num(-2.5)]).toEqual(['0,0', '0,0', '-2,5'])  // sin «-0,0»
    expect(num(0.2357, 3)).toBe('0,236')
    expect(int(19596)).toBe('19.596')
    expect(pct(0.4531)).toBe('45,3')
    expect(pct(207 / 400)).toBe('51,8')  // 0,5175 * 100 es 51,74999… en coma flotante
    expect(signed(10.76)).toBe('+10,8')
    expect(signed(-3.2)).toBe('−3,2')
    expect(signed(0)).toBe('0,0')
    expect(record(73, 9)).toBe('73-9')
    expect(ordinal(1)).toBe('1.º')
  })

  it('probabilidades: lo seguro sin decimales y lo casi seguro sin redondear hasta ahí', () => {
    expect(prob(0.5691)).toBe('56,9 %')
    expect(prob(1)).toBe('100 %')
    expect(prob(0)).toBe('0 %')
    expect(prob(0.0001)).toBe('<0,1 %')
    expect(prob(0.9999)).toBe('>99,9 %')
    expect(prob(0.0005)).toBe('0,1 %')
    expect(prob(0.9995)).toBe('>99,9 %')
    // lo que aún no se ha decidido nunca es seguro: 0 y 1 de las simulaciones se quedan en casi
    expect([prob(0, true), prob(1, true), prob(0.5691, true)]).toEqual(['<0,1 %', '>99,9 %', '56,9 %'])
  })

  it('votos: enteros sin decimales y los repartidos con el suyo, sin redondear', () => {
    expect(votes(131)).toBe('131')
    expect(votes(0)).toBe('0')
    expect(votes(42.5)).toBe('42,5')  // Magic Johnson, MVP de 1989
    expect(votes(12.8)).toBe('12,8')  // Bob McAdoo, mejor novato de 1973
  })

  it('minutos de partido como reloj', () => {
    expect(clock(46.95)).toBe('46:57')
    expect(clock(2)).toBe('2:00')
    expect(clock(0.5)).toBe('0:30')
  })

  it('altura y peso con su equivalencia', () => {
    expect(height(74)).toBe('6-2 (1,88 m)')
    expect(weight(200)).toBe('200 lb (91 kg)')
  })
})

describe('temporadas y fechas', () => {
  it('la temporada se nombra por su año de cierre', () => {
    expect(seasonLabel(2016)).toBe('2015-16')
    expect(seasonLabel(2000)).toBe('1999-00')
    expect(seasonLabel(1947)).toBe('1946-47')
  })

  it('solo acepta días reales en formato AAAA-MM-DD', () => {
    expect(isIsoDay('2007-11-14')).toBe(true)
    expect(isIsoDay('2016-02-29')).toBe(true)
    for (const bad of ['2015-02-29', '2016-13-01', '2016-6-19', '20160619', '0', '']) expect(isIsoDay(bad)).toBe(false)
  })

  it('las fechas no se mueven con la zona horaria', () => {
    expect(day('2007-11-14')).toBe('14 nov 2007')
    expect(longDay('2007-11-14')).toBe('Miércoles, 14 de noviembre de 2007')
    expect(day(null)).toBe(DASH)
  })

  it('hoy y la edad', () => {
    expect(today(new Date(2026, 11, 4))).toBe('2026-12-04')
    expect(ageOn('1988-03-14', '2016-03-13')).toBe(27)
    expect(ageOn('1988-03-14', '2016-03-14')).toBe(28)
  })
})
