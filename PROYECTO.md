# Surebets — proyecto de Jeremy

App para que los primos de Jeremy encuentren y calculen surebets. Jeremy es el dueño, como con Xyro.

## Idea principal (regla de Jeremy: lo mínimo en la app)
- **Todo lo que se pueda va en el servidor** (la PC de Jeremy): fórmulas, lectores de casas, búsqueda de surebets, usuarios.
- **La app solo muestra pantallas** y manda lo que escriben al servidor. Así no se puede copiar el trabajo con ingeniería inversa.
- Si la PC está apagada, la app no calcula. Jeremy lo aceptó.

## Etapas (en orden)
1. **Calculadora** (en el servidor, la app solo la muestra):
   - Modo normal: cuotas de 2 o 3 resultados + plata total → cuánto en cada uno, si es surebet, ganancia.
   - Modo "fijo": "a este resultado le meto S/ 70" → cuánto a los demás para ganar igual.
   - Modo "entre 2 personas": cuánto pone y cuánto gana cada uno.
   - Montos redondeados a números apostables y ganancia real con el redondeo.
   - Colores: verde 1-5 %, amarillo 5-10 %, rojo >10 % ("posible error de cuota, puede anularse").
   - Historial de cálculos.
2. **Lectores de cuotas** de las casas que usan los primos (un lector por plataforma, no por casa).
3. **Unir partidos** entre casas (misma idea que `puntaje_fuente` de Xyro).
4. **Buscador de surebets** cada pocos segundos.
5. **Potenciadores** (cuotas mejoradas de promociones): rama muy rentable, lector aparte.
6. **Avisos** al celular y botón "abrir casas".
7. **Prueba real**: los primos marcan cada surebet ✅/❌/⚠️ y eso vuelve al servidor.
Después: middles, value bets.

## Reglas fijas
- Nada de apuestas automáticas: la app solo muestra; apuesta una persona.
- Usuarios con clave; Jeremy puede cortar el acceso.
- Claves nunca en el código.
- Python estándar en el servidor (como Xyro) salvo que haga falta otra cosa.
