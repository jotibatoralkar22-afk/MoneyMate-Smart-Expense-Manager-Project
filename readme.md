# MoneyMate – Smart Expense Manager

**Smart Money. Better Future.**

MoneyMate is a Flask web application for managing income, expenses, budgets
and savings. It also predicts monthly financial health as **On Track**,
**Needs Improvement** or **Overspending**.

## Features

- User registration, login and logout with hashed passwords
- Add, view, edit and delete income and expense records
- Monthly and category-wise budgets with alerts
- Savings goals with progress bars
- Transaction search, filters and pagination
- Daily, weekly and monthly reports with Chart.js graphs
- Machine learning prediction using a Decision Tree
- Chatbot for questions about spending, savings and predictions
- Profile and password management

## Tech Stack

| Part             | Technology                         |
| ---------------- | ---------------------------------- |
| Backend          | Python, Flask                      |
| Database         | SQLite                             |
| Machine learning | scikit-learn, joblib               |
| Frontend         | HTML, CSS, Bootstrap 5, JavaScript |
| Charts           | Chart.js                           |

## Project Structure

```text
project1/
├── assets/
│   ├── dashboard.png
│   ├── saving.png
│   ├── transaction.png
│   └── reports.png
├── templates/
│   ├── index.html
│   ├── about.html
│   ├── login.html
│   ├── register.html
│   ├── dashboard.html
│   ├── add_income.html
│   ├── add_expense.html
│   ├── transactions.html
│   ├── budget.html
│   ├── savings.html
│   ├── reports.html
│   ├── predict.html
│   ├── chatbot.html
│   └── profile.html
├── app.py
├── model.py
├── model.pkl
├── db.sqlite
└── README.md
```

## Installation

1. Open a terminal in the project folder.
2. Install the dependencies:

   ```bash
   pip install flask scikit-learn joblib
   ```

3. Train the model:

   ```bash
   python model.py
   ```

4. Start the application:

   ```bash
   python app.py
   ```

5. Open http://127.0.0.1:5000 in your browser.

## How to Use

1. Register and log in.
2. Add your income and expenses.
3. Set a monthly budget and savings goals.
4. Open **Predict** to check your financial health.
5. Ask the **Chatbot** how to improve.

## Screenshots

### Dashboard

![Dashboard](assets/dashboard.png)

### Savings

![Savings](assets/saving.png)

### Transactions

![Transactions](assets/transaction.png)

### Reports

![Reports](assets/reports.png)

## Note

The model is trained on generated sample data. Its predictions are a guide,
not financial advice.
