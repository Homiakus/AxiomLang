fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut steps = 0_i64;
    for i in 1..n {
        let mut x = i;
        while x > 1 {
            let half = x / 2;
            if half * 2 == x { x = half; } else { x = x * 3 + 1; }
            steps += 1;
        }
    }
    println!("{}", steps);
}
