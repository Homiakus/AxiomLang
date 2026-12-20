fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut sum = 0;
    for i in 1..n {
        let mut a = i;
        let mut b = 104729;
        while b > 0 {
            let r = a - (a / b) * b;
            a = b;
            b = r;
        }
        sum += a;
    }
    println!("{}", sum);
}
